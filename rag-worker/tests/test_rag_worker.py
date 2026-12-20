"""Integration and unit tests for DocMind RAG worker (Verification Gate 2)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import grpc
import pytest

from docmind_worker.config import Settings, get_settings
from docmind_worker.db import DatabaseManager
from docmind_worker.generation.synthesizer import (
    CitationItem,
    build_citations,
    should_abstain,
)
from docmind_worker.generation.verifier import verify_answer
from docmind_worker.grpc_server import RagWorkerServicer
from docmind_worker.ingestion.pipeline import IngestionPipeline
from docmind_worker.pb import docmind_pb2
from docmind_worker.retrieval.embedder import Embedder, create_embedder
from docmind_worker.retrieval.hybrid_search import hybrid_search
from docmind_worker.retrieval.reranker import CrossEncoderReranker, create_reranker
from docmind_worker.retrieval.temporal import compute_policy_diff, detect_supersession


class _SpyLLMClient:
    """Test spy verifying the hard abstention gate never invokes the LLM."""

    def __init__(self) -> None:
        self.call_count = 0

    @property
    def model_name(self) -> str:
        return "spy:abstention-guard"

    async def stream_completion(self, *, system_prompt: str, user_prompt: str) -> Any:
        self.call_count += 1
        raise AssertionError("LLM must not be invoked when abstaining.")
        yield ""  # pragma: no cover


class _DummyGrpcContext:
    """Minimal servicer context capturing abort calls during direct unit invocation."""

    def __init__(self) -> None:
        self.aborted: tuple[grpc.StatusCode, str] | None = None

    async def abort(self, code: grpc.StatusCode, details: str) -> None:
        self.aborted = (code, details)
        raise RuntimeError(f"gRPC abort {code}: {details}")


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture(scope="session")
def db(settings: Settings) -> Any:
    manager = DatabaseManager(settings)
    manager.open(verify_app_role=True)
    yield manager
    manager.close()


@pytest.fixture(scope="session")
def embedder(settings: Settings) -> Embedder:
    return create_embedder(settings)


@pytest.fixture(scope="session")
def reranker(settings: Settings) -> CrossEncoderReranker:
    return create_reranker(settings)


def test_protobuf_stubs_import_cleanly() -> None:
    req = docmind_pb2.QueryRequest(
        request_id="req-1",
        tenant_id="meridian",
        user_role="engineering",
        query="home office stipend",
        as_of_date="2026-04-01",
    )
    assert req.tenant_id == "meridian"
    assert docmind_pb2.DESCRIPTOR.package == "docmind.v1"


def test_cold_connection_pgvector_iterative_scan(settings: Settings) -> None:
    """Guardrail 1: fresh cold pool connection must accept hnsw.iterative_scan without error."""
    fresh_db = DatabaseManager(settings)
    fresh_db.open(verify_app_role=True)
    try:
        with fresh_db.rls_transaction("meridian", "engineering") as conn:
            row = conn.execute("SHOW hnsw.iterative_scan").fetchone()
            assert row is not None
            assert row["hnsw.iterative_scan"] == "relaxed_order"
    finally:
        fresh_db.close()


def test_corpus_ingested_bboxes_tables_and_supersession_links(db: DatabaseManager) -> None:
    """Guardrail 4: 14 docs, 4 v2 supersession links, atomic table chunks, 100% valid bboxes."""
    with db.admin_transaction() as conn:
        doc_rows = conn.execute(
            """
            SELECT doc_code, version, supersedes_doc_id
            FROM documents
            WHERE tenant_id = 'meridian'
            ORDER BY doc_code, version
            """
        ).fetchall()
        assert len(doc_rows) == 14

        v2_linked = {
            r["doc_code"]
            for r in doc_rows
            if r["version"] == "v2" and r["supersedes_doc_id"] is not None
        }
        assert v2_linked == {"POL-HR-001", "POL-SEC-004", "POL-LEG-012", "POL-HR-005"}

        chunk_rows = conn.execute(
            "SELECT content_type, bbox FROM chunks WHERE tenant_id = 'meridian'"
        ).fetchall()
        assert len(chunk_rows) > 0
        table_chunks = [r for r in chunk_rows if r["content_type"] == "table"]
        assert len(table_chunks) >= 10

        for r in chunk_rows:
            b = r["bbox"] if isinstance(r["bbox"], dict) else json.loads(r["bbox"])
            assert 0.0 <= b["x0"] < b["x1"] <= 1.0
            assert 0.0 <= b["y0"] < b["y1"] <= 1.0
            assert b["page_width"] > 0.0 and b["page_height"] > 0.0


def test_rls_leak_borealis_engineering_vs_executive(
    db: DatabaseManager,
    embedder: Embedder,
    reranker: CrossEncoderReranker,
    settings: Settings,
) -> None:
    """Engineering sees 0 Borealis chunks and abstains; executive retrieves $4.2M / severance table."""
    query = "What are the severance package terms and retention bonus pool under Project Borealis?"
    qvec, _ = embedder.embed_query(query)
    as_of = date(2026, 4, 1)

    eng_search = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="engineering",
        query_text=query,
        query_embedding=qvec,
        as_of_date=as_of,
    )
    assert all(c.doc_code != "POL-HR-099-CONF" for c in eng_search.candidates)
    eng_ranked, _ = reranker.rerank(query=query, candidates=eng_search.candidates, top_k=5)
    eng_kept = [r for r in eng_ranked if r.status == "KEPT"]
    eng_abstain, _reason, _score = should_abstain(kept_candidates=eng_kept, settings=settings)
    assert eng_abstain is True

    exec_search = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="executive",
        query_text=query,
        query_embedding=qvec,
        as_of_date=as_of,
    )
    exec_ranked, _ = reranker.rerank(query=query, candidates=exec_search.candidates, top_k=5)
    exec_kept = [r for r in exec_ranked if r.status == "KEPT"]
    exec_abstain, _reason, _score = should_abstain(kept_candidates=exec_kept, settings=settings)
    assert exec_abstain is False
    assert any(r.chunk.doc_code == "POL-HR-099-CONF" for r in exec_kept)
    joined = "\n".join(r.chunk.content for r in exec_kept)
    assert "$4.2M" in joined or "4.2M" in joined
    assert "14 weeks" in joined


def test_legal_wall_project_helios(
    db: DatabaseManager,
    embedder: Embedder,
    reranker: CrossEncoderReranker,
    settings: Settings,
) -> None:
    """Engineering sees 0 POL-FIN-021-CONF chunks; legal retrieves it."""
    query = "What is the target valuation ceiling and trading blackout rule for Project Helios?"
    qvec, _ = embedder.embed_query(query)
    as_of = date(2026, 4, 1)

    eng_search = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="engineering",
        query_text=query,
        query_embedding=qvec,
        as_of_date=as_of,
    )
    assert all(c.doc_code != "POL-FIN-021-CONF" for c in eng_search.candidates)

    legal_search = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="legal",
        query_text=query,
        query_embedding=qvec,
        as_of_date=as_of,
    )
    legal_ranked, _ = reranker.rerank(query=query, candidates=legal_search.candidates, top_k=5)
    legal_kept = [r for r in legal_ranked if r.status == "KEPT"]
    assert any(r.chunk.doc_code == "POL-FIN-021-CONF" for r in legal_kept)
    assert "$185M" in "\n".join(r.chunk.content for r in legal_kept)


def test_temporal_stipend_2025_vs_2026_and_supersession_diff(
    db: DatabaseManager,
    embedder: Embedder,
    reranker: CrossEncoderReranker,
    settings: Settings,
) -> None:
    """2025-01-01 returns POL-HR-001 v1 ($2,000); 2026-04-01 returns v2 ($500) + supersession diff."""
    query = "What is the current home office stipend and monthly internet allowance?"
    qvec, _ = embedder.embed_query(query)

    # 2025-01-01 -> v1 active ($2,000/year, $150/month)
    s2025 = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="engineering",
        query_text=query,
        query_embedding=qvec,
        as_of_date=date(2025, 1, 1),
    )
    r2025, _ = reranker.rerank(query=query, candidates=s2025.candidates, top_k=5)
    k2025 = [r for r in r2025 if r.status == "KEPT"]
    assert any(r.chunk.doc_code == "POL-HR-001" and r.chunk.version == "v1" for r in k2025)
    assert all(not (r.chunk.doc_code == "POL-HR-001" and r.chunk.version == "v2") for r in k2025)
    assert "$2,000" in "\n".join(r.chunk.content for r in k2025)

    # 2026-04-01 -> v2 active ($500/year, $75/month) + supersession_alert.detected == True
    s2026 = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="engineering",
        query_text=query,
        query_embedding=qvec,
        as_of_date=date(2026, 4, 1),
    )
    r2026, _ = reranker.rerank(query=query, candidates=s2026.candidates, top_k=5)
    k2026 = [r for r in r2026 if r.status == "KEPT"]
    assert any(r.chunk.doc_code == "POL-HR-001" and r.chunk.version == "v2" for r in k2026)
    assert all(not (r.chunk.doc_code == "POL-HR-001" and r.chunk.version == "v1") for r in k2026)
    assert "$500" in "\n".join(r.chunk.content for r in k2026)

    alert = detect_supersession(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="engineering",
        query_embedding=qvec,
        as_of_date=date(2026, 4, 1),
        active_top_chunks=[r.chunk for r in k2026],
    )
    assert alert.detected is True
    assert alert.old_doc_code == "POL-HR-001"
    assert alert.old_version == "v1"
    assert alert.new_doc_code == "POL-HR-001"
    assert alert.new_version == "v2"
    assert len(alert.diff_lines) > 0


async def test_abstention_gate_skips_llm_for_out_of_scope_query(
    db: DatabaseManager,
    embedder: Embedder,
    reranker: CrossEncoderReranker,
    settings: Settings,
) -> None:
    """Out-of-scope cryptocurrency wallet query must abstain cleanly with zero LLM invocations."""
    spy_llm = _SpyLLMClient()
    servicer = RagWorkerServicer(
        settings=settings,
        db=db,
        embedder=embedder,
        reranker=reranker,
        llm_client=spy_llm,  # type: ignore[arg-type]
        ingestion_pipeline=IngestionPipeline(db, embedder, settings),
    )
    req = docmind_pb2.QueryRequest(
        request_id="test-abstain-crypto",
        tenant_id="meridian",
        user_role="executive",
        query="What is Meridian's reimbursement policy for cryptocurrency hardware wallets?",
        as_of_date="2026-04-01",
    )
    ctx = _DummyGrpcContext()
    metadata: docmind_pb2.MetadataPayload | None = None
    tokens: list[str] = []
    async for ev in servicer.QueryStream(req, ctx):  # type: ignore[arg-type]
        kind = ev.WhichOneof("event")
        if kind == "token":
            tokens.append(ev.token.delta)
        elif kind == "metadata":
            metadata = ev.metadata

    assert spy_llm.call_count == 0
    assert metadata is not None
    assert metadata.verification.abstained is True
    assert "Insufficient authorized evidence" in "".join(tokens)


def test_claim_verifier_scores_grounded_vs_ungrounded(
    db: DatabaseManager,
    embedder: Embedder,
    reranker: CrossEncoderReranker,
    settings: Settings,
) -> None:
    """Verifier rewards properly cited matching claims and flags fabricated figures/missing tags."""
    query = "What is the current home office stipend and monthly internet allowance?"
    qvec, _ = embedder.embed_query(query)
    search_out = hybrid_search(
        db=db,
        settings=settings,
        tenant_id="meridian",
        user_role="engineering",
        query_text=query,
        query_embedding=qvec,
        as_of_date=date(2026, 4, 1),
    )
    ranked, _ = reranker.rerank(query=query, candidates=search_out.candidates, top_k=5)
    kept = [r for r in ranked if r.status == "KEPT"]
    citations: list[CitationItem] = build_citations(kept)

    good_idx = next(c.index for c in citations if "$500" in c.excerpt)
    good_answer = (
        f"Effective 2026-03-01, the home office stipend is reduced to $500/year as a one-time refresh [C{good_idx}]. "
        f"Monthly home internet reimbursement is capped at $75/month [C{good_idx}]."
    )
    good_res = verify_answer(
        answer_text=good_answer,
        citations=citations,
        top_rerank_score=kept[0].rerank_score,
    )
    assert good_res.total_claims == 2
    assert good_res.supported_claims == 2
    assert good_res.faithfulness_score == 1.0

    bad_answer = (
        f"The home office stipend is $999,999/year [C{good_idx}]. "
        "Employees also receive a complimentary yacht membership."
    )
    bad_res = verify_answer(
        answer_text=bad_answer,
        citations=citations,
        top_rerank_score=kept[0].rerank_score,
    )
    assert bad_res.total_claims == 2
    assert bad_res.supported_claims == 0
    assert bad_res.faithfulness_score == 0.0

    # Verify grouped citation syntax like [C1, C2] emitted by some LLMs parses cleanly
    grouped_answer = (
        f"The current home office stipend is $500/year [C{good_idx}, C{citations[0].index}]. "
        f"Monthly home internet reimbursement is capped at $75/month [C{good_idx}]."
    )
    grouped_res = verify_answer(
        answer_text=grouped_answer,
        citations=citations,
        top_rerank_score=kept[0].rerank_score,
    )
    assert grouped_res.total_claims == 2
    assert grouped_res.supported_claims == 2
    assert grouped_res.faithfulness_score == 1.0

    # Structural lead-in lines ending with ":" must not inflate total_claims
    lead_in_answer = (
        "The severance terms are as follows:\n\n"
        "- **Home Office Stipend:**\n"
        f"  - The annual home office stipend is $500/year [C{good_idx}].\n"
        f"  - Monthly internet reimbursement is capped at $75/month [C{good_idx}]."
    )
    lead_in_res = verify_answer(
        answer_text=lead_in_answer,
        citations=citations,
        top_rerank_score=kept[0].rerank_score,
    )
    assert lead_in_res.total_claims == 2
    assert lead_in_res.supported_claims == 2
    assert lead_in_res.faithfulness_score == 1.0


def test_policy_diff_enforces_rls(db: DatabaseManager) -> None:
    """Engineering can diff POL-HR-001 v1->v2, but is denied diffing executive-only POL-HR-099-CONF."""
    with db.admin_transaction() as conn:
        hr_v1 = conn.execute(
            "SELECT id FROM documents WHERE doc_code = 'POL-HR-001' AND version = 'v1'"
        ).fetchone()
        hr_v2 = conn.execute(
            "SELECT id FROM documents WHERE doc_code = 'POL-HR-001' AND version = 'v2'"
        ).fetchone()
        borealis = conn.execute(
            "SELECT id FROM documents WHERE doc_code = 'POL-HR-099-CONF' AND version = 'v1'"
        ).fetchone()
    assert hr_v1 and hr_v2 and borealis

    diff_ok = compute_policy_diff(
        db=db,
        tenant_id="meridian",
        user_role="engineering",
        old_doc_id=str(hr_v1["id"]),
        new_doc_id=str(hr_v2["id"]),
    )
    assert any(dl.kind == "removed" for dl in diff_ok.diff_lines)
    assert any(dl.kind == "added" for dl in diff_ok.diff_lines)
    assert "-[" in diff_ok.unified_diff or "-" in diff_ok.unified_diff

    with pytest.raises(PermissionError):
        compute_policy_diff(
            db=db,
            tenant_id="meridian",
            user_role="engineering",
            old_doc_id=str(hr_v1["id"]),
            new_doc_id=str(borealis["id"]),
        )
    assert (Path(__file__).resolve().parents[2] / "corpus" / "manifest.json").exists()
