"""RLS-enforced temporal hybrid search combining pgvector iterative HNSW + BM25 via RRF."""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
from numpy.typing import NDArray

from docmind_worker.config import Settings
from docmind_worker.db import DatabaseManager


@dataclass(frozen=True)
class RetrievedChunk:
    """Single active chunk returned from an RLS-scoped PostgreSQL search transaction."""

    chunk_id: str
    document_id: str
    doc_code: str
    title: str
    version: str
    section_header: str
    content: str
    content_type: str
    page_number: int
    bbox_json: str
    access_roles: list[str]
    effective_from: str
    effective_to: str
    supersedes_doc_id: str
    vector_rank: int | None
    bm25_rank: int | None
    vector_sim: float
    bm25_score: float
    rrf_score: float

    @property
    def rerank_input(self) -> str:
        eff_end = self.effective_to or "Present"
        return (
            f"[Document: {self.title} ({self.doc_code} {self.version}) | "
            f"Section: {self.section_header} | "
            f"Effective: {self.effective_from} to {eff_end}]\n{self.content}"
        )


@dataclass(frozen=True)
class HybridSearchOutput:
    """Search candidates plus RLS visibility telemetry."""

    candidates: list[RetrievedChunk]
    search_ms: float
    total_corpus_chunks: int
    visible_active_chunks: int


def _row_to_chunk(row: dict[str, Any]) -> RetrievedChunk:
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
        effective_from=row["effective_from"].isoformat() if isinstance(row["effective_from"], date) else str(row["effective_from"]),
        effective_to=eff_to.isoformat() if isinstance(eff_to, date) else (str(eff_to) if eff_to else ""),
        supersedes_doc_id=str(row["supersedes_doc_id"]) if row.get("supersedes_doc_id") else "",
        vector_rank=int(row["vector_rank"]) if row.get("vector_rank") is not None else None,
        bm25_rank=int(row["bm25_rank"]) if row.get("bm25_rank") is not None else None,
        vector_sim=float(row.get("vector_sim") or 0.0),
        bm25_score=float(row.get("bm25_score") or 0.0),
        rrf_score=float(row.get("rrf_score") or 0.0),
    )


def hybrid_search(
    *,
    db: DatabaseManager,
    settings: Settings,
    tenant_id: str,
    user_role: str,
    query_text: str,
    query_embedding: NDArray[np.float32],
    as_of_date: date,
    ablation_mode: str = "full",
) -> HybridSearchOutput:
    """Execute RLS-protected temporal hybrid RRF search on docmind_app."""
    t0 = time.perf_counter()
    mode = (ablation_mode or "full").strip().lower()
    vec = np.asarray(query_embedding, dtype=np.float32)

    with db.rls_transaction(tenant_id, user_role) as conn:
        vis_row = conn.execute(
            """
            SELECT count(*)::int AS cnt
            FROM chunks
            WHERE effective_from <= %s
              AND (effective_to IS NULL OR effective_to >= %s)
            """,
            (as_of_date, as_of_date),
        ).fetchone()
        visible_active = int(vis_row["cnt"]) if vis_row else 0

        if mode == "naive_vector":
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
                WHERE c.effective_from <= %s
                  AND (c.effective_to IS NULL OR c.effective_to >= %s)
                ORDER BY c.embedding <=> %s ASC
                LIMIT %s
                """,
                (vec, vec, vec, as_of_date, as_of_date, vec, settings.hybrid_candidate_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT *
                FROM hybrid_search_chunks(%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    query_text,
                    vec,
                    as_of_date,
                    settings.hybrid_vector_limit,
                    settings.hybrid_bm25_limit,
                    settings.hybrid_candidate_limit,
                    settings.hybrid_rrf_k,
                ),
            ).fetchall()

    search_ms = (time.perf_counter() - t0) * 1000.0
    total_corpus = db.count_total_corpus_chunks(tenant_id)
    candidates = [_row_to_chunk(r) for r in rows]
    return HybridSearchOutput(
        candidates=candidates,
        search_ms=search_ms,
        total_corpus_chunks=total_corpus,
        visible_active_chunks=visible_active,
    )
