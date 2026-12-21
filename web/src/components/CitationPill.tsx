"use client";

import React, { useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import type { BriefEntry, CitationDTO } from "@/lib/types";

function parseCitationNumbers(groupText: string): number[] {
  const inner = groupText.slice(1, -1);
  const nums: number[] = [];
  for (const part of inner.split(",")) {
    const match = part.trim().match(/^C?(\d+)$/i);
    if (match) nums.push(Number.parseInt(match[1], 10));
  }
  return nums;
}

export function CitationPill({
  index,
  citation,
  onSelect,
}: {
  index: number;
  citation: CitationDTO | undefined;
  onSelect: () => void;
}) {
  const [hovered, setHovered] = useState(false);
  return (
    <span className="relative inline-block mx-0.5 align-baseline">
      <button
        type="button"
        data-testid={`citation-pill-${index}`}
        onClick={onSelect}
        onMouseEnter={() => setHovered(true)}
        onMouseLeave={() => setHovered(false)}
        disabled={!citation}
        className="inline-flex items-center rounded-[4px] border border-cite/50 bg-cite/15 px-1.5 py-0 font-mono text-[11px] font-semibold text-cite hover:bg-cite/25 transition-colors leading-[1.35] disabled:opacity-45"
      >
        [{index}]
      </button>
      {hovered && citation && (
        <span className="pointer-events-none absolute bottom-[calc(100%+6px)] left-1/2 -translate-x-1/2 z-40 w-64 rounded-[6px] border border-strong bg-elevated p-2 shadow-xl text-left block">
          <span className="block font-mono text-[10px] font-semibold text-cite">
            {citation.doc_code} {citation.version} · p.{citation.page_number}
          </span>
          <span className="block text-[11px] text-ink-primary font-medium truncate mt-0.5">
            {citation.section_header}
          </span>
          <span className="block font-serif text-[11px] text-ink-secondary line-clamp-2 mt-1">
            {citation.excerpt}
          </span>
        </span>
      )}
    </span>
  );
}

const CITATION_GROUP_RE = /(\[C\d+(?:\s*,\s*C?\d+)*\])/g;

function renderTextSegment(
  segment: string,
  idx: number,
  citeMap: Map<number, CitationDTO>,
  onSelectCitation: (citation: CitationDTO) => void,
): React.ReactNode {
  if (!/^\[C\d+(?:\s*,\s*C?\d+)*\]$/.test(segment)) return segment;
  const nums = parseCitationNumbers(segment);
  return (
    <React.Fragment key={`cg-${idx}`}>
      {nums.map((num, nIdx) => {
        const cit = citeMap.get(num);
        return (
          <CitationPill
            key={`c-${idx}-${num}-${nIdx}`}
            index={num}
            citation={cit}
            onSelect={() => {
              if (cit) onSelectCitation(cit);
            }}
          />
        );
      })}
    </React.Fragment>
  );
}

function renderWithCitations(
  children: React.ReactNode,
  citeMap: Map<number, CitationDTO>,
  onSelectCitation: (citation: CitationDTO) => void,
): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child === "string") {
      const parts = child.split(CITATION_GROUP_RE);
      if (parts.length === 1) return child;
      return parts.map((seg, i) => renderTextSegment(seg, i, citeMap, onSelectCitation));
    }
    if (React.isValidElement<{ children?: React.ReactNode }>(child) && child.props.children) {
      return React.cloneElement(child, {
        children: renderWithCitations(child.props.children, citeMap, onSelectCitation),
      });
    }
    return child;
  });
}

export function BriefAnswerBody({
  brief,
  onSelectCitation,
}: {
  brief: BriefEntry;
  onSelectCitation: (citation: CitationDTO) => void;
}) {
  const citeMap = useMemo(() => {
    const map = new Map<number, CitationDTO>();
    for (const c of brief.metadata?.citations ?? []) map.set(c.index, c);
    return map;
  }, [brief.metadata]);

  return (
    <div className="prose-brief text-[13.5px] text-ink-primary">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          p: ({ children }) => <p>{renderWithCitations(children, citeMap, onSelectCitation)}</p>,
          li: ({ children }) => <li>{renderWithCitations(children, citeMap, onSelectCitation)}</li>,
          td: ({ children }) => <td>{renderWithCitations(children, citeMap, onSelectCitation)}</td>,
          strong: ({ children }) => (
            <strong className="font-semibold text-ink-primary">
              {renderWithCitations(children, citeMap, onSelectCitation)}
            </strong>
          ),
        }}
      >
        {brief.answer}
      </ReactMarkdown>
    </div>
  );
}
