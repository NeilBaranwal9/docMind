"""Pure metric functions for DocMind's 4-stage RAG evaluation ablation."""

from __future__ import annotations

import math
from typing import Any


def _doc_matches_expected(
    chunk_doc_code: str,
    chunk_version: str,
    expected_doc_codes: list[str],
    expected_versions: list[str],
    *,
    strict_version: bool,
) -> bool:
    if chunk_doc_code not in expected_doc_codes:
        return False
    if not strict_version or not expected_versions:
        return True
    # Single doc code with version pin (temporal tests) checks exact match;
    # multi-doc queries accept any version listed in expected_versions.
    return chunk_version in expected_versions


def compute_retrieval_metrics(
    retrieved: list[dict[str, Any]],
    expected_doc_codes: list[str],
    expected_versions: list[str],
    *,
    k: int = 5,
    strict_version: bool = True,
) -> tuple[float, float, float]:
    """Compute (Recall@k, MRR@k, NDCG@k) for a single answerable query."""
    if not expected_doc_codes:
        return 0.0, 0.0, 0.0

    top = retrieved[:k]
    found_docs: set[str] = set()
    first_rel_rank: int | None = None
    relevances: list[float] = []

    seen_rel_docs: set[str] = set()
    for idx, ch in enumerate(top, start=1):
        code = str(ch["doc_code"])
        ver = str(ch["version"])
        is_rel = _doc_matches_expected(
            code,
            ver,
            expected_doc_codes,
            expected_versions,
            strict_version=strict_version,
        )
        if is_rel and code not in seen_rel_docs:
            found_docs.add(code)
            seen_rel_docs.add(code)
            if first_rel_rank is None:
                first_rel_rank = idx
            relevances.append(1.0)
        else:
            relevances.append(0.0)

    unique_expected = len(set(expected_doc_codes))
    recall = len(found_docs) / unique_expected
    mrr = (1.0 / first_rel_rank) if first_rel_rank is not None else 0.0

    dcg = sum(rel / math.log2(rank + 1) for rank, rel in enumerate(relevances, start=1) if rel > 0.0)
    ideal_count = min(unique_expected, k)
    idcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_count + 1))
    ndcg = (dcg / idcg) if idcg > 0.0 else 0.0
    return recall, mrr, ndcg


def compute_fact_coverage(texts: list[str], expected_facts: list[str]) -> float:
    """Compute fraction of expected ground-truth facts/codes present in concatenated texts."""
    if not expected_facts:
        return 1.0
    joined = " ".join(texts).lower()
    hits = 0
    for fact in expected_facts:
        if fact.lower() in joined:
            hits += 1
    return hits / len(expected_facts)


def compute_binary_f1(tp: int, fp: int, fn: int) -> float:
    """Compute binary F1 score safely without division by zero."""
    denom = (2 * tp) + fp + fn
    return (2.0 * tp) / denom if denom > 0 else 0.0
