"""Claim-level faithfulness and citation verifier for grounded DocMind responses."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from docmind_worker.generation.synthesizer import CitationItem

CITATION_GROUP_RE = re.compile(r"\[(C\d+(?:\s*[,\u2013\-]\s*C?\d+)*)\]")
CITATION_ITEM_RE = re.compile(r"C?(\d+)")
CRITICAL_TOKEN_RE = re.compile(
    r"(?:\$\s?\d[\d,]*(?:\.\d+)?[kKmMbB]?|\d+(?:\.\d+)?%|\b\d{4}-\d{2}-\d{2}\b|"
    r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b|§\s?\d+(?:\.\d+)*)"
)
WORD_RE = re.compile(r"[a-z0-9]{3,}")

STOPWORDS: frozenset[str] = frozenset(
    {
        "the", "and", "for", "that", "this", "with", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "you", "your", "our", "their", "they",
        "will", "would", "can", "could", "should", "may", "must", "shall", "under",
        "into", "than", "then", "also", "such", "all", "any", "per", "effective",
        "policy", "version", "document", "section", "based", "states", "meridian",
        "cloud", "systems", "inc", "active", "prior", "only", "when", "which", "who",
        "where", "what", "how", "more", "most", "both", "each", "other", "about",
        "between", "before", "after", "within", "over", "above", "below",
    }
)


@dataclass(frozen=True)
class ClaimCheck:
    """Verification outcome for a single extracted claim sentence or table row."""

    claim: str
    cited_indices: list[int]
    supported: bool
    reason: str


@dataclass(frozen=True)
class VerificationResult:
    """Aggregate faithfulness telemetry returned in MetadataPayload.verification."""

    abstained: bool
    abstention_reason: str
    faithfulness_score: float
    supported_claims: int
    total_claims: int
    top_rerank_score: float
    unsupported_claims: list[str] = field(default_factory=list)


def _normalize_token(tok: str) -> str:
    return re.sub(r"[\s,]+", "", tok.lower())


def _extract_citation_indices(text: str) -> list[int]:
    """Extract 1-indexed citation IDs from [C1], [C1][C2], [C1, C2], or [C1-C3]."""
    indices: list[int] = []
    for match in CITATION_GROUP_RE.finditer(text):
        inner = match.group(1)
        for part in inner.split(","):
            part_clean = part.strip()
            range_match = re.fullmatch(r"C?(\d+)\s*[\u2013\-]\s*C?(\d+)", part_clean)
            if range_match:
                start_i = int(range_match.group(1))
                end_i = int(range_match.group(2))
                if start_i <= end_i and (end_i - start_i) <= 20:
                    indices.extend(range(start_i, end_i + 1))
                continue
            item_match = CITATION_ITEM_RE.fullmatch(part_clean)
            if item_match:
                indices.append(int(item_match.group(1)))
    return list(dict.fromkeys(indices))


def _extract_claims(answer_text: str) -> list[tuple[str, list[int]]]:
    """Split markdown answer prose/tables into (claim_text, inherited_citations) tuples."""
    claims: list[tuple[str, list[int]]] = []
    active_parent_citations: list[int] = []

    for raw_line in answer_text.splitlines():
        line = raw_line.strip()
        if not line:
            active_parent_citations = []
            continue
        # Skip markdown headings and table separator rows
        if line.startswith("#") or re.fullmatch(r"[\|\-\s:]+", line):
            continue
        # Skip markdown table header lines containing no digits/citations
        if line.startswith("|") and not CITATION_GROUP_RE.search(line) and not re.search(r"\d", line):
            continue

        is_bullet = bool(re.match(r"^(?:[-*•]|\d+\.)\s+", line))
        cleaned = re.sub(r"^(?:[-*•]|\d+\.)\s+", "", line).strip()

        if cleaned.startswith("|"):
            if len(cleaned) >= 15:
                claims.append((cleaned, list(active_parent_citations)))
            continue

        line_cites = _extract_citation_indices(cleaned)
        # Strip markdown bold/italic wrappers when detecting pure structural lead-in headers
        plain_cleaned = re.sub(r"[*_`]+", "", cleaned).strip()
        is_structural_lead_in = (
            plain_cleaned.endswith(":")
            and not CRITICAL_TOKEN_RE.search(plain_cleaned)
            and not re.search(r"\d", plain_cleaned)
        )
        if is_structural_lead_in:
            if line_cites:
                active_parent_citations = line_cites
            continue

        inherited = list(active_parent_citations) if is_bullet else []
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z\[])", cleaned)
        for sent in sentences:
            s = sent.strip()
            s_plain = re.sub(r"[*_`]+", "", s).strip()
            if len(s_plain.split()) < 4 and not CRITICAL_TOKEN_RE.search(s_plain):
                continue
            if s_plain.endswith(":") and not CITATION_GROUP_RE.search(s) and not CRITICAL_TOKEN_RE.search(s_plain):
                continue
            claims.append((s, inherited))
    return claims


def _citation_haystack(cite: CitationItem) -> str:
    """Full searchable text for a citation including metadata fields (doc code, dates, title)."""
    return " ".join(
        [
            cite.title,
            cite.doc_code,
            cite.version,
            f"{cite.doc_code}-{cite.version}",
            cite.section_header,
            cite.effective_from,
            cite.effective_to or "Present",
            cite.excerpt,
        ]
    )


def verify_answer(
    *,
    answer_text: str,
    citations: list[CitationItem],
    top_rerank_score: float,
    abstained: bool = False,
    abstention_reason: str = "",
) -> VerificationResult:
    """Verify every factual claim has valid [C#] tags and token/lexical backing."""
    if abstained:
        return VerificationResult(
            abstained=True,
            abstention_reason=abstention_reason,
            faithfulness_score=1.0,
            supported_claims=0,
            total_claims=0,
            top_rerank_score=top_rerank_score,
        )

    cite_map: dict[int, CitationItem] = {c.index: c for c in citations}
    claims = _extract_claims(answer_text)
    if not claims:
        return VerificationResult(
            abstained=False,
            abstention_reason="",
            faithfulness_score=0.0,
            supported_claims=0,
            total_claims=0,
            top_rerank_score=top_rerank_score,
        )

    checks: list[ClaimCheck] = []
    for claim, inherited_cites in claims:
        unique_indices = _extract_citation_indices(claim) or inherited_cites

        if not unique_indices:
            checks.append(ClaimCheck(claim=claim, cited_indices=[], supported=False, reason="missing_citation_tag"))
            continue

        invalid = [idx for idx in unique_indices if idx not in cite_map]
        if invalid:
            checks.append(
                ClaimCheck(claim=claim, cited_indices=unique_indices, supported=False, reason=f"invalid_citation:{invalid}")
            )
            continue

        combined_raw = " ".join(_citation_haystack(cite_map[idx]) for idx in unique_indices)
        combined_norm = _normalize_token(combined_raw)
        combined_words = {w for w in WORD_RE.findall(combined_raw.lower()) if w not in STOPWORDS}

        # Check critical numeric/currency/date/code tokens
        claim_without_tags = CITATION_GROUP_RE.sub("", claim)
        critical_tokens = CRITICAL_TOKEN_RE.findall(claim_without_tags)
        missing_tokens = [
            tok for tok in critical_tokens if _normalize_token(tok) not in combined_norm
        ]
        if missing_tokens:
            checks.append(
                ClaimCheck(
                    claim=claim,
                    cited_indices=unique_indices,
                    supported=False,
                    reason=f"ungrounded_tokens:{missing_tokens}",
                )
            )
            continue

        claim_words = {w for w in WORD_RE.findall(claim_without_tags.lower()) if w not in STOPWORDS}
        if not claim_words:
            checks.append(ClaimCheck(claim=claim, cited_indices=unique_indices, supported=True, reason="ok_symbolic"))
            continue

        overlap = len(claim_words & combined_words) / len(claim_words)
        min_overlap = 0.15 if critical_tokens else 0.25
        if overlap >= min_overlap:
            checks.append(ClaimCheck(claim=claim, cited_indices=unique_indices, supported=True, reason=f"overlap={overlap:.2f}"))
        else:
            checks.append(ClaimCheck(claim=claim, cited_indices=unique_indices, supported=False, reason=f"low_overlap={overlap:.2f}"))

    supported_count = sum(1 for ch in checks if ch.supported)
    total_count = len(checks)
    score = round(supported_count / total_count, 4) if total_count > 0 else 0.0
    unsupported = [f"{ch.reason} :: {ch.claim[:160]}" for ch in checks if not ch.supported]

    return VerificationResult(
        abstained=False,
        abstention_reason="",
        faithfulness_score=score,
        supported_claims=supported_count,
        total_claims=total_count,
        top_rerank_score=top_rerank_score,
        unsupported_claims=unsupported,
    )
