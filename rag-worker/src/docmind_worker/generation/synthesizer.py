"""Grounded compliance prompt builder, citation mapper, and hard abstention gate."""

from __future__ import annotations

from dataclasses import dataclass

from docmind_worker.config import Settings
from docmind_worker.retrieval.reranker import RankedCandidate
from docmind_worker.retrieval.temporal import SupersessionAlertResult


@dataclass(frozen=True)
class CitationItem:
    """Grounded citation numbered [C1]..[Ck] exposed to the gateway and UI."""

    index: int
    chunk_id: str
    document_id: str
    doc_code: str
    title: str
    version: str
    page_number: int
    section_header: str
    excerpt: str
    bbox_json: str
    effective_from: str
    effective_to: str
    access_roles: list[str]
    content_type: str


def build_abstention_message(as_of_date: str, user_role: str) -> str:
    """Return the exact deterministic abstention statement from SPEC Section 5."""
    return (
        f"Insufficient authorized evidence as of {as_of_date} for role '{user_role}'. "
        "No active policy clauses accessible to your permission level address this question."
    )


def should_abstain(
    *,
    kept_candidates: list[RankedCandidate],
    settings: Settings,
) -> tuple[bool, str, float]:
    """Evaluate the hard abstention gate prior to invoking the LLM."""
    if not kept_candidates:
        return True, "No active policy chunks visible for this role and effective date.", 0.0
    top_score = kept_candidates[0].rerank_score
    if top_score < settings.abstention_threshold:
        return (
            True,
            f"Top rerank score {top_score:.3f} fell below abstention threshold {settings.abstention_threshold:.2f}.",
            top_score,
        )
    return False, "", top_score


def build_citations(kept_candidates: list[RankedCandidate]) -> list[CitationItem]:
    """Map kept reranked chunks to 1-indexed [C1]..[Ck] CitationItem records."""
    citations: list[CitationItem] = []
    for idx, ranked in enumerate(kept_candidates, start=1):
        c = ranked.chunk
        citations.append(
            CitationItem(
                index=idx,
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                doc_code=c.doc_code,
                title=c.title,
                version=c.version,
                page_number=c.page_number,
                section_header=c.section_header,
                excerpt=c.content,
                bbox_json=c.bbox_json,
                effective_from=c.effective_from,
                effective_to=c.effective_to,
                access_roles=list(c.access_roles),
                content_type=c.content_type,
            )
        )
    return citations


def build_grounded_prompts(
    *,
    query: str,
    user_role: str,
    as_of_date: str,
    citations: list[CitationItem],
    supersession: SupersessionAlertResult,
) -> tuple[str, str]:
    """Build strict zero-hallucination system and user prompts citing [C1]..[Ck]."""
    context_blocks: list[str] = []
    for cite in citations:
        eff_end = cite.effective_to or "Present (Active)"
        context_blocks.append(
            f"[C{cite.index}] Document: {cite.title} ({cite.doc_code} {cite.version}) | "
            f"Section: {cite.section_header} | Page: {cite.page_number} | "
            f"Effective: {cite.effective_from} to {eff_end}\n"
            f"{cite.excerpt}"
        )
    context_text = "\n\n---\n\n".join(context_blocks)

    supersession_note = ""
    if supersession.detected and supersession.new_doc_code:
        supersession_note = (
            f"\nIMPORTANT TEMPORAL NOTE: An older policy version ({supersession.old_doc_code} "
            f"{supersession.old_version}, effective {supersession.old_effective_range}) matched this "
            f"topic but is superseded as of {as_of_date} by {supersession.new_doc_code} "
            f"{supersession.new_version} (effective {supersession.new_effective_range}). "
            "Explicitly state the active rule's effective date and note that it superseded the older version."
        )

    system_prompt = (
        "You are DocMind, an enterprise compliance & policy analyst for Meridian Cloud Systems.\n"
        "STRICT GROUNDING RULES:\n"
        "1. Answer ONLY using facts explicitly stated in the numbered evidence blocks [C1] through [C"
        f"{len(citations)}].\n"
        "2. Place inline citation tags like [C1] (or [C1][C2], never comma-grouped [C1, C2]) at the END of "
        "EVERY single factual sentence AND EVERY bullet item immediately before/after the period.\n"
        "   Example format:\n"
        "   The annual home office stipend is $500/year effective 2026-03-01 [C1].\n"
        "   - Monthly internet reimbursement is capped at $75/month [C1][C2].\n"
        "3. Never invent numbers, extrapolate rules, or mention policies not present in the evidence blocks.\n"
        "4. If a table compares values, preserve exact figures verbatim and cite the block tag.\n"
        "5. Write concisely in crisp, direct compliance prose (avoid filler greetings).\n"
        "6. If the evidence blocks do not actually answer the question, respond strictly with: "
        f"\"{build_abstention_message(as_of_date, user_role)}\""
    )

    user_prompt = (
        f"Active Role: {user_role}\n"
        f"As-of Effective Date: {as_of_date}\n"
        f"{supersession_note}\n\n"
        f"EVIDENCE BLOCKS:\n{context_text}\n\n"
        f"QUESTION: {query}\n\n"
        "Provide a concise, fully cited compliance answer using ONLY the evidence blocks above."
    )
    return system_prompt, user_prompt
