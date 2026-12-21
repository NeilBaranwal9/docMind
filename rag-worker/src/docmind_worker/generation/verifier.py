"""Claim-level faithfulness and citation verifier for grounded DocMind responses."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from docmind_worker.generation.synthesizer import CitationItem

CITATION_GROUP_RE = re.compile(r"\[(C\d+(?:\s*[,\u2013\-]\s*C?\d+)*)\]")
CITATION_ITEM_RE = re.compile(r"C?(\d+)")
CITATION_RANGE_RE = re.compile(r"C?(\d+)\s*[\u2013\-]\s*C?(\d+)")
CRITICAL_TOKEN_RE = re.compile(
    r"(?:\$\s?\d[\d,]*(?:\.\d+)?[kKmMbB]?|\d+(?:\.\d+)?%|\b\d{4}-\d{2}-\d{2}\b|"
    r"\b[A-Z]{2,}(?:-[A-Z0-9]+)+\b|§\s?\d+(?:\.\d+)*)"
)
WORD_RE = re.compile(r"[a-z0-9]{3,}")
BULLET_PREFIX_RE = re.compile(r"^(?:[-*•]|\d+\.)\s+")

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
    claim: str
    cited_indices: list[int]
    supported: bool
    reason: str


@dataclass(frozen=True)
class VerificationResult:
    abstained: bool
    abstention_reason: str
    faithfulness_score: float
    supported_claims: int
    total_claims: int
    top_rerank_score: float
    unsupported_claims: list[str] = field(default_factory=list)


def _normalize_token(tok: str) -> str:
    return re.sub(r"[\s,]+", "", tok.lower())


def _expand_citation_part(part: str) -> list[int]:
    part_clean = part.strip()
    range_match = CITATION_RANGE_RE.fullmatch(part_clean)
    if range_match:
        start_i, end_i = int(range_match.group(1)), int(range_match.group(2))
        return list(range(start_i, end_i + 1)) if start_i <= end_i <= start_i + 20 else []
    item_match = CITATION_ITEM_RE.fullmatch(part_clean)
    return [int(item_match.group(1))] if item_match else []


def _extract_citation_indices(text: str) -> list[int]:
    indices: list[int] = []
    for match in CITATION_GROUP_RE.finditer(text):
        for part in match.group(1).split(","):
            indices.extend(_expand_citation_part(part))
    return list(dict.fromkeys(indices))


def _is_skippable_markdown_line(line: str) -> bool:
    if line.startswith("#") or re.fullmatch(r"[\|\-\s:]+", line):
        return True
    return line.startswith("|") and not CITATION_GROUP_RE.search(line) and not re.search(r"\d", line)


def _is_structural_lead_in(cleaned: str) -> bool:
    plain = re.sub(r"[*_`]+", "", cleaned).strip()
    return plain.endswith(":") and not CRITICAL_TOKEN_RE.search(plain) and not re.search(r"\d", plain)


def _split_line_sentences(cleaned: str, inherited: list[int]) -> list[tuple[str, list[int]]]:
    out: list[tuple[str, list[int]]] = []
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z\[])", cleaned):
        s = sent.strip()
        s_plain = re.sub(r"[*_`]+", "", s).strip()
        if len(s_plain.split()) < 4 and not CRITICAL_TOKEN_RE.search(s_plain):
            continue
        if s_plain.endswith(":") and not CITATION_GROUP_RE.search(s) and not CRITICAL_TOKEN_RE.search(s_plain):
            continue
        out.append((s, inherited))
    return out


def _process_claim_line(line: str, parent_cites: list[int]) -> tuple[list[tuple[str, list[int]]], list[int]]:
    if not line:
        return [], []
    if _is_skippable_markdown_line(line):
        return [], parent_cites
    is_bullet = bool(BULLET_PREFIX_RE.match(line))
    cleaned = BULLET_PREFIX_RE.sub("", line).strip()
    if cleaned.startswith("|"):
        return ([(cleaned, list(parent_cites))] if len(cleaned) >= 15 else []), parent_cites
    if _is_structural_lead_in(cleaned):
        return [], _extract_citation_indices(cleaned) or parent_cites
    return _split_line_sentences(cleaned, list(parent_cites) if is_bullet else []), parent_cites


def _extract_claims(answer_text: str) -> list[tuple[str, list[int]]]:
    claims: list[tuple[str, list[int]]] = []
    parent_cites: list[int] = []
    for raw_line in answer_text.splitlines():
        line_claims, parent_cites = _process_claim_line(raw_line.strip(), parent_cites)
        claims.extend(line_claims)
    return claims


def _citation_haystack(cite: CitationItem) -> str:
    return " ".join(
        [cite.title, cite.doc_code, cite.version, f"{cite.doc_code}-{cite.version}", cite.section_header, cite.effective_from, cite.effective_to or "Present", cite.excerpt]
    )


def _score_lexical_support(claim_body: str, combined_raw: str, has_critical: bool) -> tuple[bool, str]:
    claim_words = {w for w in WORD_RE.findall(claim_body.lower()) if w not in STOPWORDS}
    if not claim_words:
        return True, "ok_symbolic"
    combined_words = {w for w in WORD_RE.findall(combined_raw.lower()) if w not in STOPWORDS}
    overlap = len(claim_words & combined_words) / len(claim_words)
    min_overlap = 0.15 if has_critical else 0.25
    ok = overlap >= min_overlap
    return ok, f"{'overlap' if ok else 'low_overlap'}={overlap:.2f}"


def _check_single_claim(claim: str, inherited_cites: list[int], cite_map: dict[int, CitationItem]) -> ClaimCheck:
    indices = _extract_citation_indices(claim) or inherited_cites
    if not indices:
        return ClaimCheck(claim, [], False, "missing_citation_tag")
    invalid = [idx for idx in indices if idx not in cite_map]
    if invalid:
        return ClaimCheck(claim, indices, False, f"invalid_citation:{invalid}")
    combined_raw = " ".join(_citation_haystack(cite_map[idx]) for idx in indices)
    claim_body = CITATION_GROUP_RE.sub("", claim)
    critical = CRITICAL_TOKEN_RE.findall(claim_body)
    missing = [tok for tok in critical if _normalize_token(tok) not in _normalize_token(combined_raw)]
    if missing:
        return ClaimCheck(claim, indices, False, f"ungrounded_tokens:{missing}")
    ok, reason = _score_lexical_support(claim_body, combined_raw, bool(critical))
    return ClaimCheck(claim, indices, ok, reason)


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
        return VerificationResult(True, abstention_reason, 1.0, 0, 0, top_rerank_score)
    claims = _extract_claims(answer_text)
    if not claims:
        return VerificationResult(False, "", 0.0, 0, 0, top_rerank_score)
    cite_map = {c.index: c for c in citations}
    checks = [_check_single_claim(claim, inherited, cite_map) for claim, inherited in claims]
    supported = sum(1 for ch in checks if ch.supported)
    total = len(checks)
    return VerificationResult(
        abstained=False,
        abstention_reason="",
        faithfulness_score=round(supported / total, 4),
        supported_claims=supported,
        total_claims=total,
        top_rerank_score=top_rerank_score,
        unsupported_claims=[f"{ch.reason} :: {ch.claim[:160]}" for ch in checks if not ch.supported],
    )
