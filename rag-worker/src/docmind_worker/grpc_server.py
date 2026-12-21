"""gRPC servicer implementing docmind.v1.RagWorker."""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from datetime import date
from pathlib import Path
from typing import Any

import grpc
import numpy as np
from prometheus_client import Counter, Histogram

from docmind_worker.config import Settings, allowed_access_tags
from docmind_worker.db import DatabaseManager
from docmind_worker.generation.llm_client import LLMClient
from docmind_worker.generation.synthesizer import (
    CitationItem,
    build_abstention_message,
    build_citations,
    build_grounded_prompts,
    should_abstain,
)
from docmind_worker.generation.verifier import VerificationResult, verify_answer
from docmind_worker.ingestion.pipeline import IngestionPipeline
from docmind_worker.pb import docmind_pb2, docmind_pb2_grpc
from docmind_worker.retrieval.embedder import Embedder
from docmind_worker.retrieval.hybrid_search import HybridSearchOutput, hybrid_search
from docmind_worker.retrieval.reranker import CrossEncoderReranker, RankedCandidate
from docmind_worker.retrieval.temporal import (
    SupersessionAlertResult,
    compute_policy_diff,
    detect_supersession,
)

logger = logging.getLogger(__name__)

QUERIES_TOTAL = Counter("docmind_worker_queries_total", "Total QueryStream RPCs processed by the RAG worker", ["role", "abstained"])
STAGE_LATENCY_MS = Histogram(
    "docmind_worker_stage_duration_ms",
    "Latency distribution in milliseconds per RAG worker stage",
    ["stage"],
    buckets=(5, 10, 25, 50, 100, 250, 500, 1000, 2500, 5000, 15000, 45000),
)
INGESTIONS_TOTAL = Counter("docmind_worker_ingestions_total", "Total document ingestions processed", ["status"])


def _to_proto_citations(citations: list[CitationItem]) -> list[docmind_pb2.Citation]:
    return [
        docmind_pb2.Citation(
            index=c.index, chunk_id=c.chunk_id, document_id=c.document_id, doc_code=c.doc_code,
            title=c.title, version=c.version, page_number=c.page_number, section_header=c.section_header,
            excerpt=c.excerpt, bbox_json=c.bbox_json, effective_from=c.effective_from,
            effective_to=c.effective_to, access_roles=c.access_roles, content_type=c.content_type,
        )
        for c in citations
    ]


def _build_xray_protos(ranked: list[RankedCandidate], supersession: SupersessionAlertResult) -> list[docmind_pb2.XRayCandidate]:
    out: list[docmind_pb2.XRayCandidate] = []
    for r in ranked[:10]:
        ch = r.chunk
        item = docmind_pb2.XRayCandidate(
            chunk_id=ch.chunk_id, document_id=ch.document_id, doc_code=ch.doc_code, version=ch.version,
            section_header=ch.section_header, page_number=ch.page_number, bbox_json=ch.bbox_json,
            vector_sim=ch.vector_sim, bm25_score=ch.bm25_score, rrf_score=ch.rrf_score,
            rerank_score=r.rerank_score, status=r.status,
        )
        if ch.bm25_rank is not None:
            item.bm25_rank = ch.bm25_rank
        if ch.vector_rank is not None:
            item.vector_rank = ch.vector_rank
        out.append(item)
    for sx in supersession.superseded_xray[:3]:
        out.append(
            docmind_pb2.XRayCandidate(
                chunk_id=sx.chunk_id, document_id=sx.document_id, doc_code=sx.doc_code, version=sx.version,
                section_header=sx.section_header, page_number=sx.page_number, bbox_json=sx.bbox_json,
                vector_sim=sx.vector_sim, bm25_score=0.0, rrf_score=0.0, rerank_score=0.0, status="SUPERSEDED",
            )
        )
    return out


def _to_supersession_proto(sup: SupersessionAlertResult) -> docmind_pb2.SupersessionAlert:
    return docmind_pb2.SupersessionAlert(
        detected=sup.detected, old_doc_id=sup.old_doc_id, old_doc_code=sup.old_doc_code, old_version=sup.old_version,
        old_effective_range=sup.old_effective_range, old_excerpt=sup.old_excerpt, new_doc_id=sup.new_doc_id,
        new_doc_code=sup.new_doc_code, new_version=sup.new_version, new_effective_range=sup.new_effective_range,
        new_excerpt=sup.new_excerpt, diff_lines=sup.diff_lines,
    )


def _build_metadata_event(
    *,
    citations: list[CitationItem],
    xray: list[docmind_pb2.XRayCandidate],
    sup_proto: docmind_pb2.SupersessionAlert,
    search_out: HybridSearchOutput,
    user_role: str,
    embed_ms: float,
    rerank_ms: float,
    llm_ttft_ms: float,
    llm_total_ms: float,
    model_name: str,
    superseded_count: int,
    ver: VerificationResult,
) -> docmind_pb2.QueryEvent:
    return docmind_pb2.QueryEvent(
        metadata=docmind_pb2.MetadataPayload(
            citations=_to_proto_citations(citations),
            xray_candidates=xray,
            supersession_alert=sup_proto,
            telemetry=docmind_pb2.Telemetry(
                embed_ms=embed_ms, bm25_vector_ms=search_out.search_ms, rerank_ms=rerank_ms,
                llm_ttft_ms=llm_ttft_ms, llm_total_ms=llm_total_ms,
                rls_role_enforced=user_role, rls_allowed_tags=allowed_access_tags(user_role),
                total_corpus_chunks=search_out.total_corpus_chunks,
                visible_active_chunks=search_out.visible_active_chunks,
                superseded_candidates=superseded_count, model_name=model_name,
            ),
            verification=docmind_pb2.Verification(
                abstained=ver.abstained, abstention_reason=ver.abstention_reason,
                faithfulness_score=ver.faithfulness_score, supported_claims=ver.supported_claims,
                total_claims=ver.total_claims, top_rerank_score=ver.top_rerank_score,
            ),
        )
    )


async def _validate_query_request(request: docmind_pb2.QueryRequest, context: grpc.aio.ServicerContext) -> tuple[str, str, date]:
    user_role = request.user_role.strip().lower()
    if not user_role:
        await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "user_role is required.")
    query_text = request.query.strip()
    if not query_text:
        await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "query is required.")
    as_of_raw = request.as_of_date.strip() or date.today().isoformat()
    try:
        return user_role, query_text, date.fromisoformat(as_of_raw)
    except ValueError:
        await context.abort(grpc.StatusCode.INVALID_ARGUMENT, f"Invalid as_of_date '{as_of_raw}'; expected YYYY-MM-DD.")
        raise AssertionError("unreachable") from None


def _persist_uploaded_pdf(request: docmind_pb2.IngestRequest, corpus_dir: Path) -> tuple[Path, str, str]:
    safe_name = Path(request.filename or f"{request.doc_code}-{request.version}.pdf").name
    corpus_dir.mkdir(parents=True, exist_ok=True)
    target_path = corpus_dir / safe_name
    target_path.write_bytes(request.pdf_bytes)
    return target_path, f"corpus/pdfs/{safe_name}", safe_name


def _resolve_ingest_source(request: docmind_pb2.IngestRequest, corpus_dir: Path) -> tuple[Path, str, str] | None:
    if request.pdf_bytes:
        return _persist_uploaded_pdf(request, corpus_dir)
    storage = request.storage_path.strip()
    if not storage:
        return None
    pdf_path = Path(storage)
    return pdf_path, storage, request.filename.strip() or pdf_path.name


def _build_terminal_outcome(
    *,
    abstain: bool,
    abstain_reason: str,
    top_score: float,
    kept: list[RankedCandidate],
    as_of_iso: str,
    user_role: str,
    default_model: str,
) -> tuple[list[CitationItem], str, str, str, str, VerificationResult]:
    if abstain:
        text = build_abstention_message(as_of_iso, user_role)
        ver = verify_answer(
            answer_text=text, citations=[], top_rerank_score=top_score, abstained=True, abstention_reason=abstain_reason
        )
        return [], "abstain", abstain_reason, text, default_model, ver
    citations = build_citations(kept)
    text = f"[retrieval_only] Retrieved {len(citations)} grounded active citation(s); LLM synthesis skipped."
    return citations, "retrieve_only", f"citations={len(citations)} (LLM skipped)", text, "retrieval_only", VerificationResult(False, "", 0.0, 0, 0, top_score)


def _retrieval_stage_events(
    search_out: HybridSearchOutput, kept: list[RankedCandidate], rerank_ms: float
) -> list[docmind_pb2.QueryEvent]:
    rerank_detail = f"kept={len(kept)} top_score={kept[0].rerank_score:.3f}" if kept else "kept=0"
    retrieve_detail = f"{len(search_out.candidates)} candidates ({search_out.visible_active_chunks}/{search_out.total_corpus_chunks} visible)"
    return [
        docmind_pb2.QueryEvent(stage=docmind_pb2.StageUpdate(stage="retrieve", detail=retrieve_detail, elapsed_ms=search_out.search_ms)),
        docmind_pb2.QueryEvent(stage=docmind_pb2.StageUpdate(stage="rerank", detail=rerank_detail, elapsed_ms=rerank_ms)),
    ]


def _terminal_query_events(
    *,
    stage_name: str,
    stage_detail: str,
    text: str,
    citations: list[CitationItem],
    xray: list[docmind_pb2.XRayCandidate],
    sup_proto: docmind_pb2.SupersessionAlert,
    search_out: HybridSearchOutput,
    user_role: str,
    embed_ms: float,
    rerank_ms: float,
    model_name: str,
    superseded_count: int,
    ver: VerificationResult,
) -> list[docmind_pb2.QueryEvent]:
    QUERIES_TOTAL.labels(role=user_role, abstained="true" if ver.abstained else "false").inc()
    return [
        docmind_pb2.QueryEvent(stage=docmind_pb2.StageUpdate(stage=stage_name, detail=stage_detail, elapsed_ms=0.0)),
        docmind_pb2.QueryEvent(token=docmind_pb2.TokenChunk(delta=text)),
        _build_metadata_event(
            citations=citations, xray=xray, sup_proto=sup_proto, search_out=search_out, user_role=user_role,
            embed_ms=embed_ms, rerank_ms=rerank_ms, llm_ttft_ms=0.0, llm_total_ms=0.0,
            model_name=model_name, superseded_count=superseded_count, ver=ver,
        ),
    ]


class RagWorkerServicer(docmind_pb2_grpc.RagWorkerServicer):
    """Implements QueryStream, EmbedText, IngestDocument, and ComputePolicyDiff."""

    def __init__(
        self,
        *,
        settings: Settings,
        db: DatabaseManager,
        embedder: Embedder,
        reranker: CrossEncoderReranker,
        llm_client: LLMClient,
        ingestion_pipeline: IngestionPipeline,
    ) -> None:
        self._settings = settings
        self._db = db
        self._embedder = embedder
        self._reranker = reranker
        self._llm = llm_client
        self._ingestion = ingestion_pipeline

    async def _resolve_query_vector(self, request: docmind_pb2.QueryRequest, query_text: str) -> tuple[np.ndarray[Any, np.dtype[np.float32]], float]:
        if len(request.query_embedding) == self._settings.embedding_dim:
            return np.asarray(request.query_embedding, dtype=np.float32), 0.0
        vec, embed_ms = await asyncio.to_thread(self._embedder.embed_query, query_text)
        return vec, embed_ms

    async def _stream_llm_synthesis(
        self,
        request: docmind_pb2.QueryRequest,
        context: grpc.aio.ServicerContext,
        query_text: str,
        user_role: str,
        as_of_iso: str,
        citations: list[CitationItem],
        supersession: SupersessionAlertResult,
        top_score: float,
    ) -> AsyncIterator[tuple[str | None, float, float, VerificationResult | None]]:
        sys_prompt, usr_prompt = build_grounded_prompts(query=query_text, user_role=user_role, as_of_date=as_of_iso, citations=citations, supersession=supersession)
        llm_start = time.perf_counter()
        llm_ttft_ms = 0.0
        parts: list[str] = []
        try:
            async for delta in self._llm.stream_completion(system_prompt=sys_prompt, user_prompt=usr_prompt):
                if not parts:
                    llm_ttft_ms = (time.perf_counter() - llm_start) * 1000.0
                parts.append(delta)
                yield delta, llm_ttft_ms, 0.0, None
        except Exception as exc:
            logger.exception("LLM synthesis failed for request_id=%s", request.request_id)
            await context.abort(grpc.StatusCode.UNAVAILABLE, f"LLM synthesis failed: {exc}")
        llm_total_ms = (time.perf_counter() - llm_start) * 1000.0
        STAGE_LATENCY_MS.labels(stage="synthesize").observe(llm_total_ms)
        full_answer = "".join(parts).strip()
        model_abstained = build_abstention_message(as_of_iso, user_role).lower() in full_answer.lower()
        ver = verify_answer(
            answer_text=full_answer, citations=citations, top_rerank_score=top_score,
            abstained=model_abstained,
            abstention_reason="Model determined retrieved evidence did not directly answer the question." if model_abstained else "",
        )
        yield None, llm_ttft_ms, llm_total_ms, ver

    def _run_retrieval_bundle(
        self,
        *,
        tenant_id: str,
        user_role: str,
        query_text: str,
        query_vec: np.ndarray[Any, np.dtype[np.float32]],
        as_of_date: date,
        top_k: int,
        ablation_mode: str,
    ) -> tuple[HybridSearchOutput, list[RankedCandidate], list[RankedCandidate], float, SupersessionAlertResult]:
        search_out = hybrid_search(
            db=self._db, settings=self._settings, tenant_id=tenant_id, user_role=user_role,
            query_text=query_text, query_embedding=query_vec, as_of_date=as_of_date, ablation_mode=ablation_mode,
        )
        ranked, rerank_ms = self._reranker.rerank(query=query_text, candidates=search_out.candidates, top_k=top_k, ablation_mode=ablation_mode)
        kept = [r for r in ranked if r.status == "KEPT"]
        supersession = detect_supersession(
            db=self._db, settings=self._settings, tenant_id=tenant_id,
            user_role=user_role, query_embedding=query_vec, as_of_date=as_of_date, active_top_chunks=[r.chunk for r in kept],
        )
        return search_out, ranked, kept, rerank_ms, supersession

    def _normalize_query_params(self, request: docmind_pb2.QueryRequest) -> tuple[str, int, str]:
        tenant_id = request.tenant_id.strip() or self._settings.tenant_id
        top_k = int(request.top_k) if request.top_k > 0 else self._settings.rerank_top_k
        ablation_mode = request.ablation_mode.strip() or "full"
        return tenant_id, top_k, ablation_mode

    async def _stream_verified_synthesis(
        self,
        *,
        request: docmind_pb2.QueryRequest,
        context: grpc.aio.ServicerContext,
        query_text: str,
        user_role: str,
        as_of_iso: str,
        citations: list[CitationItem],
        xray: list[docmind_pb2.XRayCandidate],
        sup_proto: docmind_pb2.SupersessionAlert,
        supersession: SupersessionAlertResult,
        search_out: HybridSearchOutput,
        embed_ms: float,
        rerank_ms: float,
        top_score: float,
    ) -> AsyncIterator[docmind_pb2.QueryEvent]:
        yield docmind_pb2.QueryEvent(stage=docmind_pb2.StageUpdate(stage="synthesize", detail=self._llm.model_name, elapsed_ms=0.0))
        llm_ttft_ms = llm_total_ms = 0.0
        final_ver: VerificationResult | None = None
        async for delta, ttft, total, ver_opt in self._stream_llm_synthesis(
            request, context, query_text, user_role, as_of_iso, citations, supersession, top_score
        ):
            llm_ttft_ms = ttft
            if delta is not None:
                yield docmind_pb2.QueryEvent(token=docmind_pb2.TokenChunk(delta=delta))
            else:
                llm_total_ms, final_ver = total, ver_opt
        assert final_ver is not None
        yield docmind_pb2.QueryEvent(stage=docmind_pb2.StageUpdate(stage="verify", detail=f"{final_ver.supported_claims}/{final_ver.total_claims} claims verified", elapsed_ms=0.0))
        QUERIES_TOTAL.labels(role=user_role, abstained="true" if final_ver.abstained else "false").inc()
        yield _build_metadata_event(
            citations=citations, xray=xray, sup_proto=sup_proto, search_out=search_out, user_role=user_role,
            embed_ms=embed_ms, rerank_ms=rerank_ms, llm_ttft_ms=llm_ttft_ms, llm_total_ms=llm_total_ms,
            model_name=self._llm.model_name, superseded_count=len(supersession.superseded_xray), ver=final_ver,
        )

    async def QueryStream(self, request: docmind_pb2.QueryRequest, context: grpc.aio.ServicerContext) -> AsyncIterator[docmind_pb2.QueryEvent]:
        user_role, query_text, as_of_date = await _validate_query_request(request, context)
        tenant_id, top_k, ablation_mode = self._normalize_query_params(request)

        query_vec, embed_ms = await self._resolve_query_vector(request, query_text)
        STAGE_LATENCY_MS.labels(stage="embed").observe(embed_ms)
        yield docmind_pb2.QueryEvent(stage=docmind_pb2.StageUpdate(stage="embed", detail=self._embedder.model_name, elapsed_ms=embed_ms))

        search_out, ranked, kept, rerank_ms, supersession = await asyncio.to_thread(
            self._run_retrieval_bundle, tenant_id=tenant_id, user_role=user_role, query_text=query_text,
            query_vec=query_vec, as_of_date=as_of_date, top_k=top_k, ablation_mode=ablation_mode,
        )
        STAGE_LATENCY_MS.labels(stage="retrieve").observe(search_out.search_ms)
        STAGE_LATENCY_MS.labels(stage="rerank").observe(rerank_ms)
        for ev in _retrieval_stage_events(search_out, kept, rerank_ms):
            yield ev

        xray, sup_proto = _build_xray_protos(ranked, supersession), _to_supersession_proto(supersession)
        abstain, abstain_reason, top_score = should_abstain(kept_candidates=kept, settings=self._settings)
        if abstain or request.retrieval_only:
            citations, stage_name, stage_detail, text, model_name, ver = _build_terminal_outcome(
                abstain=abstain, abstain_reason=abstain_reason, top_score=top_score, kept=kept,
                as_of_iso=as_of_date.isoformat(), user_role=user_role, default_model=self._llm.model_name,
            )
            for ev in _terminal_query_events(
                stage_name=stage_name, stage_detail=stage_detail, text=text, citations=citations, xray=xray,
                sup_proto=sup_proto, search_out=search_out, user_role=user_role, embed_ms=embed_ms,
                rerank_ms=rerank_ms, model_name=model_name, superseded_count=len(supersession.superseded_xray), ver=ver,
            ):
                yield ev
            return

        async for ev in self._stream_verified_synthesis(
            request=request, context=context, query_text=query_text, user_role=user_role,
            as_of_iso=as_of_date.isoformat(), citations=build_citations(kept), xray=xray, sup_proto=sup_proto,
            supersession=supersession, search_out=search_out, embed_ms=embed_ms, rerank_ms=rerank_ms, top_score=top_score,
        ):
            yield ev

    async def EmbedText(self, request: docmind_pb2.EmbedRequest, context: grpc.aio.ServicerContext) -> docmind_pb2.EmbedResponse:
        text = request.text.strip()
        if not text:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "text is required.")
        vec, elapsed_ms = await asyncio.to_thread(self._embedder.embed_query, text)
        STAGE_LATENCY_MS.labels(stage="embed").observe(elapsed_ms)
        return docmind_pb2.EmbedResponse(embedding=vec.tolist(), dimension=len(vec), embed_ms=elapsed_ms, model=self._embedder.model_name)

    def _run_ingest_sync(self, request: docmind_pb2.IngestRequest, resolved: tuple[Path, str, str]) -> docmind_pb2.IngestResponse:
        pdf_path, storage_path, filename = resolved
        res = self._ingestion.ingest_document(
            tenant_id=request.tenant_id.strip() or self._settings.tenant_id,
            doc_code=request.doc_code.strip(), version=request.version.strip(), title=request.title.strip(),
            category=request.category.strip() or "Policy", access_roles=list(request.access_roles),
            effective_from=request.effective_from.strip(), effective_to=request.effective_to.strip() or None,
            pdf_path=pdf_path, filename=filename, storage_path=storage_path,
            supersedes_ref=request.supersedes_doc_id.strip() or None,
        )
        INGESTIONS_TOTAL.labels(status=res.status).inc()
        return docmind_pb2.IngestResponse(
            document_id=res.document_id, doc_code=res.doc_code, version=res.version,
            page_count=res.page_count, chunk_count=res.chunk_count, status=res.status,
        )

    async def IngestDocument(self, request: docmind_pb2.IngestRequest, context: grpc.aio.ServicerContext) -> docmind_pb2.IngestResponse:
        if not (request.doc_code.strip() and request.version.strip() and request.title.strip()):
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "doc_code, version, and title are required.")
        try:
            resolved = _resolve_ingest_source(request, self._settings.corpus_dir)
            if resolved is None:
                await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "Either pdf_bytes or storage_path is required.")
                return docmind_pb2.IngestResponse(status="FAILED", error_message="Missing PDF input.")
            return await asyncio.to_thread(self._run_ingest_sync, request, resolved)
        except Exception as exc:
            logger.exception("IngestDocument failed for %s %s", request.doc_code, request.version)
            INGESTIONS_TOTAL.labels(status="FAILED").inc()
            return docmind_pb2.IngestResponse(doc_code=request.doc_code, version=request.version, status="FAILED", error_message=str(exc))

    async def ComputePolicyDiff(self, request: docmind_pb2.DiffRequest, context: grpc.aio.ServicerContext) -> docmind_pb2.DiffResponse:
        user_role = request.user_role.strip().lower()
        if not user_role:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, "user_role is required.")
        try:
            diff_res = await asyncio.to_thread(
                compute_policy_diff, db=self._db, tenant_id=request.tenant_id.strip() or self._settings.tenant_id,
                user_role=user_role, old_doc_id=request.old_doc_id, new_doc_id=request.new_doc_id,
            )
        except PermissionError as exc:
            await context.abort(grpc.StatusCode.PERMISSION_DENIED, str(exc))
        except ValueError as exc:
            await context.abort(grpc.StatusCode.INVALID_ARGUMENT, str(exc))

        lines = []
        for dl in diff_res.diff_lines:
            proto_line = docmind_pb2.DiffLine(kind=dl.kind, text=dl.text)
            if dl.old_line is not None:
                proto_line.old_line = dl.old_line
            if dl.new_line is not None:
                proto_line.new_line = dl.new_line
            lines.append(proto_line)
        return docmind_pb2.DiffResponse(
            old_doc_id=diff_res.old_doc_id, old_doc_code=diff_res.old_doc_code, old_version=diff_res.old_version,
            old_title=diff_res.old_title, old_effective_range=diff_res.old_effective_range,
            new_doc_id=diff_res.new_doc_id, new_doc_code=diff_res.new_doc_code, new_version=diff_res.new_version,
            new_title=diff_res.new_title, new_effective_range=diff_res.new_effective_range,
            diff_lines=lines, unified_diff=diff_res.unified_diff,
        )
