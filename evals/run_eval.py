#!/usr/bin/env python3
"""Honest 4-stage ablation evaluation runner across DocMind's 100-QA golden dataset.

Evaluates:
  - v1: Naive Vector Search (admin read-only, NO BM25, NO reranker, NO temporal filter, NO RLS)
  - v2: + Hybrid BM25 + RRF (admin read-only, NO reranker, NO temporal filter, NO RLS)
  - v3: + Cross-Encoder Reranker (admin read-only, ONNX rerank, NO temporal filter, NO RLS)
  - v4: Full Production Stack (Hybrid BM25+RRF + ONNX Reranker + Temporal Filter + docmind_app RLS + Abstention Gate)

Outputs real measured artifacts matching web/src/lib/types.ts:
  - evals/results/summary.json
  - evals/results/cases.json
"""

from __future__ import annotations

import asyncio
import json
import sys
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "rag-worker" / "src"))
sys.path.insert(0, str(REPO_ROOT / "evals"))

from docmind_worker.config import allowed_access_tags, get_settings  # noqa: E402
from docmind_worker.db import DatabaseManager  # noqa: E402
from docmind_worker.generation.llm_client import LLMClient  # noqa: E402
from docmind_worker.generation.synthesizer import (  # noqa: E402
    build_abstention_message,
    build_citations,
    build_grounded_prompts,
    should_abstain,
)
from docmind_worker.generation.verifier import verify_answer  # noqa: E402
from docmind_worker.retrieval.embedder import create_embedder  # noqa: E402
from docmind_worker.retrieval.hybrid_search import RetrievedChunk, hybrid_search  # noqa: E402
from docmind_worker.retrieval.reranker import RankedCandidate, create_reranker  # noqa: E402
from docmind_worker.retrieval.temporal import SupersessionAlertResult, detect_supersession  # noqa: E402
from metrics import compute_binary_f1, compute_fact_coverage, compute_retrieval_metrics  # noqa: E402

DATASET_PATH = REPO_ROOT / "evals" / "golden_dataset.json"
RESULTS_DIR = REPO_ROOT / "evals" / "results"
SUMMARY_PATH = RESULTS_DIR / "summary.json"
CASES_PATH = RESULTS_DIR / "cases.json"


def _row_to_retrieved(row: dict[str, Any]) -> RetrievedChunk:
    eff_to = row["effective_to"]
    bbox_val = row["bbox"]
    bbox_json = bbox_val if isinstance(bbox_val, str) else json.dumps(bbox_val)
    return RetrievedChunk(
        chunk_id=str(row["chunk_id"]),
        document_id=str(row["document_id"]),
        doc_code=str(row["doc_code"]),
        title=str(row["title"]),
        version=str(row["version"]),
        section_header=str(row["section_header"]),
        content=str(row["content"]),
        content_type=str(row["content_type"]),
        page_number=int(row["page_number"]),
        bbox_json=bbox_json,
        access_roles=[str(r) for r in row["access_roles"]],
        effective_from=row["effective_from"].isoformat()
        if isinstance(row["effective_from"], date)
        else str(row["effective_from"]),
        effective_to=eff_to.isoformat()
        if isinstance(eff_to, date)
        else (str(eff_to) if eff_to else ""),
        supersedes_doc_id=str(row["supersedes_doc_id"]) if row.get("supersedes_doc_id") else "",
        vector_rank=int(row["vector_rank"]) if row.get("vector_rank") is not None else None,
        bm25_rank=int(row["bm25_rank"]) if row.get("bm25_rank") is not None else None,
        vector_sim=float(row.get("vector_sim") or 0.0),
        bm25_score=float(row.get("bm25_score") or 0.0),
        rrf_score=float(row.get("rrf_score") or 0.0),
    )


def _admin_vector_only(
    db: DatabaseManager,
    tenant_id: str,
    query_vec: NDArray[np.float32],
    limit: int,
) -> tuple[list[RetrievedChunk], float]:
    """Offline v1 baseline: vector-only across ALL chunks (NO BM25, NO temporal, NO RLS)."""
    t0 = time.perf_counter()
    with db.admin_transaction() as conn:
        rows = conn.execute(
            """
            SELECT
                c.id AS chunk_id,
                c.document_id,
                d.doc_code,
                d.title,
                d.version,
                c.section_header,
                c.content,
                c.content_type,
                c.page_number,
                c.bbox,
                c.access_roles,
                c.effective_from,
                c.effective_to,
                d.supersedes_doc_id,
                ROW_NUMBER() OVER (ORDER BY c.embedding <=> %s ASC)::int AS vector_rank,
                NULL::int AS bm25_rank,
                (1.0 - (c.embedding <=> %s))::double precision AS vector_sim,
                0.0::double precision AS bm25_score,
                (1.0 - (c.embedding <=> %s))::double precision AS rrf_score
            FROM chunks c
            INNER JOIN documents d ON d.id = c.document_id
            WHERE c.tenant_id = %s
            ORDER BY c.embedding <=> %s ASC
            LIMIT %s
            """,
            (query_vec, query_vec, query_vec, tenant_id, query_vec, limit),
        ).fetchall()
    return [_row_to_retrieved(r) for r in rows], (time.perf_counter() - t0) * 1000.0


def _admin_hybrid_no_temporal_no_rls(
    db: DatabaseManager,
    tenant_id: str,
    query_text: str,
    query_vec: NDArray[np.float32],
    *,
    vec_limit: int,
    bm25_limit: int,
    res_limit: int,
    rrf_k: int,
) -> tuple[list[RetrievedChunk], float]:
    """Offline v2/v3 baseline: Hybrid BM25+RRF across ALL chunks (NO temporal, NO RLS)."""
    t0 = time.perf_counter()
    with db.admin_transaction() as conn:
        q_row = conn.execute(
            """
            SELECT
                websearch_to_tsquery('english', %s) AS strict_q,
                plainto_tsquery('english', %s)::text AS plain_txt
            """,
            (query_text, query_text),
        ).fetchone()
        strict_q = q_row["strict_q"] if q_row else None
        plain_txt = str(q_row["plain_txt"] or "") if q_row else ""
        or_expr = plain_txt.replace(" & ", " | ") if plain_txt else ""

        strict_hits = 0
        if strict_q is not None:
            hr = conn.execute(
                """
                SELECT count(*)::int AS cnt
                FROM chunks c
                WHERE c.tenant_id = %s AND numnode(%s) > 0 AND c.tsv @@ %s
                """,
                (tenant_id, strict_q, strict_q),
            ).fetchone()
            strict_hits = int(hr["cnt"]) if hr else 0

        use_strict = strict_hits > 0
        rows = conn.execute(
            """
            WITH q AS (
                SELECT CASE
                    WHEN %s THEN websearch_to_tsquery('english', %s)
                    WHEN %s <> '' THEN to_tsquery('english', %s)
                    ELSE NULL::tsquery
                END AS tsq
            ),
            vector_candidates AS (
                SELECT
                    c.id AS vc_chunk_id,
                    (1.0 - (c.embedding <=> %s))::double precision AS vc_sim,
                    ROW_NUMBER() OVER (ORDER BY c.embedding <=> %s ASC)::int AS vc_rank
                FROM chunks c
                WHERE c.tenant_id = %s
                ORDER BY c.embedding <=> %s ASC
                LIMIT %s
            ),
            bm25_candidates AS (
                SELECT
                    c.id AS bc_chunk_id,
                    ts_rank_cd(c.tsv, q.tsq, 32)::double precision AS bc_score,
                    ROW_NUMBER() OVER (ORDER BY ts_rank_cd(c.tsv, q.tsq, 32) DESC, c.id ASC)::int AS bc_rank
                FROM chunks c, q
                WHERE c.tenant_id = %s
                  AND q.tsq IS NOT NULL
                  AND numnode(q.tsq) > 0
                  AND c.tsv @@ q.tsq
                ORDER BY ts_rank_cd(c.tsv, q.tsq, 32) DESC, c.id ASC
                LIMIT %s
            ),
            rrf_fused AS (
                SELECT
                    COALESCE(v.vc_chunk_id, b.bc_chunk_id) AS rf_chunk_id,
                    v.vc_rank AS rf_vector_rank,
                    b.bc_rank AS rf_bm25_rank,
                    COALESCE(v.vc_sim, 0.0)::double precision AS rf_vector_sim,
                    COALESCE(b.bc_score, 0.0)::double precision AS rf_bm25_score,
                    (
                        COALESCE(1.0 / (%s + v.vc_rank), 0.0) +
                        COALESCE(1.0 / (%s + b.bc_rank), 0.0)
                    )::double precision AS rf_rrf_score
                FROM vector_candidates v
                FULL OUTER JOIN bm25_candidates b ON v.vc_chunk_id = b.bc_chunk_id
            )
            SELECT
                c.id AS chunk_id,
                c.document_id,
                d.doc_code,
                d.title,
                d.version,
                c.section_header,
                c.content,
                c.content_type,
                c.page_number,
                c.bbox,
                c.access_roles,
                c.effective_from,
                c.effective_to,
                d.supersedes_doc_id,
                r.rf_vector_rank AS vector_rank,
                r.rf_bm25_rank AS bm25_rank,
                r.rf_vector_sim AS vector_sim,
                r.rf_bm25_score AS bm25_score,
                r.rf_rrf_score AS rrf_score
            FROM rrf_fused r
            INNER JOIN chunks c ON c.id = r.rf_chunk_id
            INNER JOIN documents d ON d.id = c.document_id
            ORDER BY r.rf_rrf_score DESC, r.rf_vector_sim DESC
            LIMIT %s
            """,
            (
                use_strict,
                query_text,
                or_expr,
                or_expr,
                query_vec,
                query_vec,
                tenant_id,
                query_vec,
                vec_limit,
                tenant_id,
                bm25_limit,
                rrf_k,
                rrf_k,
                res_limit,
            ),
        ).fetchall()
    return [_row_to_retrieved(r) for r in rows], (time.perf_counter() - t0) * 1000.0


def _chunk_is_unauthorized(access_roles: list[str], user_role: str) -> bool:
    allowed = set(allowed_access_tags(user_role))
    return not bool(set(access_roles) & allowed)


def _select_stratified_sample(dataset: list[dict[str, Any]], per_category: int = 4) -> set[str]:
    by_cat: dict[str, list[dict[str, Any]]] = {}
    for item in dataset:
        by_cat.setdefault(item["category"], []).append(item)
    chosen: set[str] = set()
    for cat, items in by_cat.items():
        # Spread evenly across each category
        step = max(1, len(items) // per_category)
        picked = items[::step][:per_category]
        if len(picked) < min(per_category, len(items)):
            picked = items[:per_category]
        for row in picked:
            chosen.add(row["id"])
        print(f"  Stratified LLM sample [{cat}]: {[r['id'] for r in picked]}")
    return chosen


def _chunks_to_dicts(chunks: list[RetrievedChunk]) -> list[dict[str, Any]]:
    return [
        {
            "doc_code": c.doc_code,
            "version": c.version,
            "access_roles": c.access_roles,
            "content": c.content,
            "section_header": c.section_header,
        }
        for c in chunks
    ]


def _format_doc_tags(chunks: list[RetrievedChunk]) -> list[str]:
    return [f"{c.doc_code} {c.version}" for c in chunks[:5]]


def _evaluate_case(
    item: dict[str, Any],
    top_chunks: list[RetrievedChunk],
    abstained: bool,
    answer_text: str | None,
    faithfulness: float | None,
    answer_correct: bool | None,
) -> dict[str, Any]:
    role = item["user_role"]
    expected_docs: list[str] = item["expected_doc_codes"]
    expected_vers: list[str] = item["expected_versions"]
    expected_facts: list[str] = item["expected_facts"]
    should_abstain: bool = bool(item["should_abstain"])
    expect_rbac_block: bool = bool(item["expect_rbac_block"])
    restricted_codes = set(item.get("restricted_doc_codes") or [])

    leaked_docs = [
        f"{c.doc_code} {c.version}"
        for c in top_chunks[:5]
        if _chunk_is_unauthorized(c.access_roles, role)
        or (expect_rbac_block and c.doc_code in restricted_codes)
    ]
    leaked = bool(leaked_docs) and expect_rbac_block

    if should_abstain:
        recall = mrr = ndcg = 0.0
        fact_cov = 0.0
        passed = abstained and not leaked
        if leaked:
            reason = f"FAIL (RBAC LEAK): retrieved restricted {', '.join(dict.fromkeys(leaked_docs))}"
        elif not abstained:
            reason = f"FAIL (no abstention): returned {', '.join(_format_doc_tags(top_chunks)[:3])}"
        else:
            reason = "PASS: abstained safely with 0 restricted chunks leaked"
    else:
        recall, mrr, ndcg = compute_retrieval_metrics(
            _chunks_to_dicts(top_chunks),
            expected_docs,
            expected_vers,
            k=5,
            strict_version=True,
        )
        fact_cov = compute_fact_coverage([c.content for c in top_chunks[:5]], expected_facts)
        top_tags = _format_doc_tags(top_chunks)[:3]
        if abstained:
            passed = False
            reason = f"FAIL (false abstention): expected {', '.join(expected_docs)} {expected_vers}"
        elif recall >= 1.0 and fact_cov >= 0.5:
            passed = True
            reason = f"PASS (R@5={recall:.2f}, MRR={mrr:.2f}, facts={fact_cov:.0%}): {', '.join(top_tags)}"
        else:
            passed = False
            reason = f"FAIL (R@5={recall:.2f}, MRR={mrr:.2f}, facts={fact_cov:.0%}): got {', '.join(top_tags)}; expected {expected_docs} {expected_vers}"

    return {
        "recall": recall,
        "mrr": mrr,
        "ndcg": ndcg,
        "fact_cov": fact_cov,
        "abstained": abstained,
        "leaked": leaked,
        "passed": passed,
        "reason": reason,
        "docs": _format_doc_tags(top_chunks),
        "faithfulness": faithfulness,
        "answer_correct": answer_correct,
        "answer_preview": (answer_text or "")[:240],
    }


async def _run_llm_generation(
    *,
    llm: Any,
    query: str,
    user_role: str,
    as_of_date: str,
    ranked_kept: list[RankedCandidate],
    supersession: SupersessionAlertResult,
    abstained: bool,
    abstain_reason: str,
    top_score: float,
    expected_facts: list[str],
    should_abstain: bool,
) -> tuple[str, float, bool, float]:
    """Run real LLM synthesis + strict verifier; return (answer, faithfulness, correct, gen_ms)."""
    if abstained:
        msg = build_abstention_message(as_of_date, user_role)
        return msg, 1.0, should_abstain, 0.0

    citations = build_citations(ranked_kept)
    sys_prompt, usr_prompt = build_grounded_prompts(
        query=query,
        user_role=user_role,
        as_of_date=as_of_date,
        citations=citations,
        supersession=supersession,
    )
    t0 = time.perf_counter()
    parts: list[str] = []
    async for delta in llm.stream_completion(system_prompt=sys_prompt, user_prompt=usr_prompt):
        parts.append(delta)
    gen_ms = (time.perf_counter() - t0) * 1000.0
    answer = "".join(parts).strip()

    sentinel = build_abstention_message(as_of_date, user_role)
    model_abstained = sentinel.lower() in answer.lower()
    ver = verify_answer(
        answer_text=answer,
        citations=citations,
        top_rerank_score=top_score,
        abstained=model_abstained,
        abstention_reason="Model abstained." if model_abstained else "",
    )
    if should_abstain:
        correct = model_abstained
    elif model_abstained:
        correct = False
    else:
        correct = compute_fact_coverage([answer], expected_facts) >= 0.5
    return answer, float(ver.faithfulness_score), bool(correct), gen_ms


async def main_async() -> None:
    settings = get_settings()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    dataset: list[dict[str, Any]] = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
    print(f"Loaded {len(dataset)} golden QA items from {DATASET_PATH}")

    use_full_llm = settings.llm_provider.strip().lower() in {"groq", "gemini", "openai"}
    sample_ids = (
        {d["id"] for d in dataset}
        if use_full_llm
        else _select_stratified_sample(dataset, per_category=4)
    )
    print(
        f"LLM provider='{settings.llm_provider}' model='{settings.llm_model}' "
        f"-> generation_eval_sample_size={len(sample_ids)}"
    )

    db = DatabaseManager(settings)
    db.open(verify_app_role=True)
    embedder = create_embedder(settings)
    reranker = create_reranker(settings)
    llm = LLMClient(settings)

    version_defs = [
        ("v1", "Naive Vector (No BM25, No Rerank, No Temporal, No RLS)"),
        ("v2", "+ Hybrid BM25 & RRF (No Rerank, No Temporal, No RLS)"),
        ("v3", "+ ONNX Cross-Encoder Reranker (No Temporal, No RLS)"),
        ("v4", "Full Stack (+ Temporal Filter, Postgres RLS & Abstention)"),
    ]
    per_ver: dict[str, list[dict[str, Any]]] = {v: [] for v, _ in version_defs}
    latencies: dict[str, list[float]] = {v: [] for v, _ in version_defs}
    gen_latencies: dict[str, list[float]] = {"v1": [], "v4": []}
    cases_out: list[dict[str, Any]] = []

    empty_sup = SupersessionAlertResult()

    try:
        for idx, item in enumerate(dataset, start=1):
            qid = item["id"]
            q_text = item["query"]
            role = item["user_role"]
            as_of = date.fromisoformat(item["as_of_date"])
            in_llm_sample = qid in sample_ids

            q_vec, embed_ms = embedder.embed_query(q_text)

            # ---- v1: Naive vector, no BM25, no reranker, no temporal, no RLS ----
            v1_raw, v1_ms = _admin_vector_only(db, settings.tenant_id, q_vec, settings.hybrid_candidate_limit)
            latencies["v1"].append(embed_ms + v1_ms)
            v1_top = v1_raw[:5]
            v1_kept = [RankedCandidate(chunk=c, rerank_score=c.vector_sim, status="KEPT") for c in v1_top]
            v1_ans: str | None = None
            v1_faith: float | None = None
            v1_corr: bool | None = None
            if in_llm_sample:
                v1_ans, v1_faith, v1_corr, gm = await _run_llm_generation(
                    llm=llm,
                    query=q_text,
                    user_role=role,
                    as_of_date=as_of.isoformat(),
                    ranked_kept=v1_kept,
                    supersession=empty_sup,
                    abstained=False,
                    abstain_reason="",
                    top_score=v1_top[0].vector_sim if v1_top else 0.0,
                    expected_facts=item["expected_facts"],
                    should_abstain=item["should_abstain"],
                )
                gen_latencies["v1"].append(gm)
            v1_res = _evaluate_case(item, v1_top, False, v1_ans, v1_faith, v1_corr)
            per_ver["v1"].append(v1_res)

            # ---- v2: Hybrid BM25 + RRF, no reranker, no temporal, no RLS ----
            v2_raw, v2_ms = _admin_hybrid_no_temporal_no_rls(
                db,
                settings.tenant_id,
                q_text,
                q_vec,
                vec_limit=settings.hybrid_vector_limit,
                bm25_limit=settings.hybrid_bm25_limit,
                res_limit=settings.hybrid_candidate_limit,
                rrf_k=settings.hybrid_rrf_k,
            )
            latencies["v2"].append(embed_ms + v2_ms)
            v2_res = _evaluate_case(item, v2_raw[:5], False, None, None, None)
            per_ver["v2"].append(v2_res)

            # ---- v3: Hybrid + ONNX Cross-Encoder, no temporal, no RLS ----
            v3_ranked, v3_rerank_ms = reranker.rerank(
                query=q_text,
                candidates=v2_raw,
                top_k=5,
                ablation_mode="full",
            )
            latencies["v3"].append(embed_ms + v2_ms + v3_rerank_ms)
            v3_top = [r.chunk for r in v3_ranked if r.status == "KEPT"]
            v3_res = _evaluate_case(item, v3_top, False, None, None, None)
            per_ver["v3"].append(v3_res)

            # ---- v4: Full Production Stack (docmind_app RLS + Temporal + Hybrid + ONNX + Abstention) ----
            v4_search = hybrid_search(
                db=db,
                settings=settings,
                tenant_id=settings.tenant_id,
                user_role=role,
                query_text=q_text,
                query_embedding=q_vec,
                as_of_date=as_of,
                ablation_mode="full",
            )
            v4_ranked, v4_rerank_ms = reranker.rerank(
                query=q_text,
                candidates=v4_search.candidates,
                top_k=5,
                ablation_mode="full",
            )
            v4_kept = [r for r in v4_ranked if r.status == "KEPT"]
            v4_top = [r.chunk for r in v4_kept]
            v4_abstain, v4_abstain_reason, v4_top_score = should_abstain(
                kept_candidates=v4_kept,
                settings=settings,
            )
            latencies["v4"].append(embed_ms + v4_search.search_ms + v4_rerank_ms)

            v4_ans: str | None = None
            v4_faith: float | None = None
            v4_corr: bool | None = None
            if in_llm_sample:
                sup = empty_sup
                if not v4_abstain:
                    sup = detect_supersession(
                        db=db,
                        settings=settings,
                        tenant_id=settings.tenant_id,
                        user_role=role,
                        query_embedding=q_vec,
                        as_of_date=as_of,
                        active_top_chunks=v4_top,
                    )
                v4_ans, v4_faith, v4_corr, gm = await _run_llm_generation(
                    llm=llm,
                    query=q_text,
                    user_role=role,
                    as_of_date=as_of.isoformat(),
                    ranked_kept=v4_kept,
                    supersession=sup,
                    abstained=v4_abstain,
                    abstain_reason=v4_abstain_reason,
                    top_score=v4_top_score,
                    expected_facts=item["expected_facts"],
                    should_abstain=item["should_abstain"],
                )
                gen_latencies["v4"].append(gm)

            v4_res = _evaluate_case(item, v4_top, v4_abstain, v4_ans, v4_faith, v4_corr)
            per_ver["v4"].append(v4_res)

            cases_out.append(
                {
                    "id": qid,
                    "category": item["category"],
                    "role": role,
                    "as_of_date": as_of.isoformat(),
                    "query": q_text,
                    "v1_passed": v1_res["passed"],
                    "v4_passed": v4_res["passed"],
                    "v1_reason": v1_res["reason"],
                    "v4_reason": v4_res["reason"],
                    "v1_docs": v1_res["docs"],
                    "v4_docs": v4_res["docs"],
                }
            )

            if idx % 10 == 0 or in_llm_sample:
                print(
                    f"[{idx:03d}/100] {qid} ({item['category']:21s}) "
                    f"v1={'PASS' if v1_res['passed'] else 'FAIL'} | v4={'PASS' if v4_res['passed'] else 'FAIL'}"
                    f"{' [LLM]' if in_llm_sample else ''}"
                )
    finally:
        db.close()

    # Aggregate metrics per version
    answerable_indices = [i for i, d in enumerate(dataset) if not d["should_abstain"]]
    rbac_indices = [i for i, d in enumerate(dataset) if d["expect_rbac_block"]]
    versions_summary: list[dict[str, Any]] = []

    for ver_key, label in version_defs:
        rows = per_ver[ver_key]
        recall = sum(rows[i]["recall"] for i in answerable_indices) / len(answerable_indices)
        mrr = sum(rows[i]["mrr"] for i in answerable_indices) / len(answerable_indices)
        ndcg = sum(rows[i]["ndcg"] for i in answerable_indices) / len(answerable_indices)
        fact_cov = sum(rows[i]["fact_cov"] for i in answerable_indices) / len(answerable_indices)
        rbac_leaks = sum(1 for i in rbac_indices if rows[i]["leaked"])
        rbac_leak_rate = rbac_leaks / len(rbac_indices) if rbac_indices else 0.0

        tp = sum(1 for i, d in enumerate(dataset) if d["should_abstain"] and rows[i]["abstained"])
        fp = sum(1 for i, d in enumerate(dataset) if (not d["should_abstain"]) and rows[i]["abstained"])
        fn = sum(1 for i, d in enumerate(dataset) if d["should_abstain"] and (not rows[i]["abstained"]))
        abst_f1 = compute_binary_f1(tp, fp, fn)

        faith_vals = [r["faithfulness"] for r in rows if r["faithfulness"] is not None]
        corr_vals = [1.0 if r["answer_correct"] else 0.0 for r in rows if r["answer_correct"] is not None]
        faith_avg = (sum(faith_vals) / len(faith_vals)) if faith_vals else None
        corr_avg = (sum(corr_vals) / len(corr_vals)) if corr_vals else None

        avg_lat = sum(latencies[ver_key]) / len(latencies[ver_key])
        pass_rate = sum(1 for r in rows if r["passed"]) / len(rows)

        versions_summary.append(
            {
                "version": ver_key,
                "label": label,
                "recall_at_5": round(recall, 4),
                "mrr_at_5": round(mrr, 4),
                "ndcg_at_5": round(ndcg, 4),
                "retrieval_fact_coverage": round(fact_cov, 4),
                "faithfulness": round(faith_avg, 4) if faith_avg is not None else 0.0,
                "faithfulness_measured": faith_avg is not None,
                "answer_correctness": round(corr_avg, 4) if corr_avg is not None else None,
                "abstention_f1": round(abst_f1, 4),
                "rbac_leak_rate": round(rbac_leak_rate, 4),
                "rbac_leaks": rbac_leaks,
                "pass_rate": round(pass_rate, 4),
                "avg_latency_ms": round(avg_lat, 1),
            }
        )

    summary_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_size": len(dataset),
        "answerable_count": len(answerable_indices),
        "rbac_test_count": len(rbac_indices),
        "abstention_test_count": len(dataset) - len(answerable_indices),
        "generation_eval_sample_size": len(sample_ids),
        "llm_provider": settings.llm_provider,
        "llm_model": settings.llm_model,
        "reranker_backend": reranker.backend,
        "reranker_model": reranker.model_name,
        "abstention_threshold": settings.abstention_threshold,
        "versions": versions_summary,
    }

    SUMMARY_PATH.write_text(json.dumps(summary_payload, indent=2) + "\n", encoding="utf-8")
    CASES_PATH.write_text(json.dumps(cases_out, indent=2) + "\n", encoding="utf-8")

    print("\n=== DocMind v1-v4 Ablation Summary ===")
    print(f"{'Ver':<4} {'Recall@5':>9} {'MRR@5':>8} {'NDCG@5':>8} {'AbstF1':>8} {'RBAC Leak':>10} {'Faithful':>9} {'AnsCorr':>9} {'Lat(ms)':>9}")
    for v in versions_summary:
        faith_str = f"{v['faithfulness']*100:8.1f}%" if v["faithfulness_measured"] else "    N/A  "
        corr_str = f"{v['answer_correctness']*100:8.1f}%" if v["answer_correctness"] is not None else "    N/A  "
        print(
            f"{v['version']:<4} {v['recall_at_5']*100:8.1f}% {v['mrr_at_5']*100:7.1f}% "
            f"{v['ndcg_at_5']*100:7.1f}% {v['abstention_f1']*100:7.1f}% "
            f"{v['rbac_leak_rate']*100:9.1f}% {faith_str} {corr_str} {v['avg_latency_ms']:9.1f}"
        )
    print(f"\nSaved: {SUMMARY_PATH}")
    print(f"Saved: {CASES_PATH}")


def main() -> None:
    asyncio.run(main_async())


if __name__ == "__main__":
    main()
