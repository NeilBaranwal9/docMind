"""DocMind worker entrypoint running gRPC (50051) and FastAPI admin/metrics (8001)."""

from __future__ import annotations

import asyncio
import logging
import signal
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from typing import Any

import grpc
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, Response, UploadFile
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from docmind_worker.config import Settings, get_settings
from docmind_worker.db import DatabaseManager
from docmind_worker.generation.llm_client import LLMClient
from docmind_worker.grpc_server import RagWorkerServicer
from docmind_worker.ingestion.pipeline import IngestionPipeline
from docmind_worker.pb import docmind_pb2_grpc
from docmind_worker.retrieval.embedder import Embedder, create_embedder
from docmind_worker.retrieval.reranker import CrossEncoderReranker, create_reranker

logger = logging.getLogger(__name__)


class WorkerState:
    """Shared initialized runtime components for FastAPI and gRPC."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = DatabaseManager(settings)
        self.embedder: Embedder | None = None
        self.reranker: CrossEncoderReranker | None = None
        self.llm_client = LLMClient(settings)
        self.ingestion_pipeline: IngestionPipeline | None = None
        self.grpc_server: grpc.aio.Server | None = None

    def initialize(self) -> None:
        self.db.open(verify_app_role=True)
        self.embedder = create_embedder(self.settings)
        self.reranker = create_reranker(self.settings)
        self.ingestion_pipeline = IngestionPipeline(self.db, self.embedder, self.settings)

    def shutdown(self) -> None:
        self.db.close()


def create_app(state: WorkerState) -> FastAPI:
    """Build the FastAPI admin, health, metrics, and ingestion HTTP server."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> Any:
        yield

    app = FastAPI(title="DocMind RAG Worker Admin API", version="0.1.0", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict[str, Any]:
        db_ok = await asyncio.to_thread(state.db.ping)
        if not db_ok:
            raise HTTPException(status_code=503, detail="Database unreachable")
        return {
            "status": "healthy",
            "db": "ok",
            "embedding_model": state.embedder.model_name if state.embedder else "",
            "reranker_model": state.reranker.model_name if state.reranker else "",
            "llm_model": state.llm_client.model_name,
        }

    @app.get("/metrics")
    async def metrics() -> Response:
        return Response(content=generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/documents")
    async def list_documents(role: str = "engineering", tenant_id: str | None = None) -> dict[str, Any]:
        """List documents visible under strict PostgreSQL RLS for debugging/inspection."""
        t_id = (tenant_id or state.settings.tenant_id).strip()

        def _query() -> list[dict[str, Any]]:
            with state.db.rls_transaction(t_id, role) as conn:
                rows = conn.execute(
                    """
                    SELECT
                        d.id, d.doc_code, d.version, d.title, d.category,
                        d.access_roles, d.effective_from, d.effective_to,
                        d.supersedes_doc_id, d.page_count,
                        (SELECT count(*)::int FROM chunks c WHERE c.document_id = d.id) AS chunk_count
                    FROM documents d
                    ORDER BY d.doc_code ASC, d.version ASC
                    """
                ).fetchall()
                return [
                    {
                        "id": str(r["id"]),
                        "doc_code": str(r["doc_code"]),
                        "version": str(r["version"]),
                        "title": str(r["title"]),
                        "category": str(r["category"]),
                        "access_roles": list(r["access_roles"]),
                        "effective_from": r["effective_from"].isoformat(),
                        "effective_to": r["effective_to"].isoformat() if r["effective_to"] else None,
                        "supersedes_doc_id": str(r["supersedes_doc_id"]) if r["supersedes_doc_id"] else None,
                        "page_count": int(r["page_count"]),
                        "chunk_count": int(r["chunk_count"]),
                    }
                    for r in rows
                ]

        docs = await asyncio.to_thread(_query)
        return {"tenant_id": t_id, "role": role, "count": len(docs), "documents": docs}

    def _persist_validated_pdf(filename: str | None, doc_code: str, version: str, pdf_bytes: bytes) -> tuple[Path, str]:
        if not pdf_bytes.startswith(b"%PDF"):
            raise HTTPException(status_code=400, detail="Uploaded file is not a valid PDF.")
        safe_name = Path(filename or f"{doc_code}-{version}.pdf").name
        state.settings.corpus_dir.mkdir(parents=True, exist_ok=True)
        dest_path = state.settings.corpus_dir / safe_name
        dest_path.write_bytes(pdf_bytes)
        return dest_path, safe_name

    def _parse_roles_csv(raw_roles: str) -> list[str]:
        roles = [r.strip().lower() for r in raw_roles.split(",") if r.strip()]
        if not roles:
            raise HTTPException(status_code=400, detail="At least one access_role is required.")
        return roles

    @app.post("/ingest")
    async def ingest_upload(
        file: UploadFile = File(...),  # noqa: B008
        doc_code: str = Form(...),
        version: str = Form(...),
        title: str = Form(...),
        category: str = Form("Policy"),
        access_roles: str = Form(...),
        effective_from: str = Form(...),
        effective_to: str = Form(""),
        supersedes_doc_id: str = Form(""),
        tenant_id: str = Form(""),
    ) -> dict[str, Any]:
        if state.ingestion_pipeline is None:
            raise HTTPException(status_code=503, detail="Ingestion pipeline not initialized.")
        roles = _parse_roles_csv(access_roles)
        dest_path, safe_name = _persist_validated_pdf(file.filename, doc_code, version, await file.read())
        result = await asyncio.to_thread(
            state.ingestion_pipeline.ingest_document,
            tenant_id=tenant_id.strip() or state.settings.tenant_id,
            doc_code=doc_code.strip(),
            version=version.strip(),
            title=title.strip(),
            category=category.strip(),
            access_roles=roles,
            effective_from=effective_from.strip(),
            effective_to=effective_to.strip() or None,
            pdf_path=dest_path,
            filename=safe_name,
            storage_path=f"corpus/pdfs/{safe_name}",
            supersedes_ref=supersedes_doc_id.strip() or None,
        )
        return {
            "document_id": result.document_id,
            "doc_code": result.doc_code,
            "version": result.version,
            "page_count": result.page_count,
            "chunk_count": result.chunk_count,
            "table_chunk_count": result.table_chunk_count,
            "parser_backend": result.parser_backend,
            "supersedes_doc_id": result.supersedes_doc_id,
            "status": result.status,
        }

    @app.post("/ingest/corpus")
    async def ingest_corpus() -> dict[str, Any]:
        if state.ingestion_pipeline is None:
            raise HTTPException(status_code=503, detail="Ingestion pipeline not initialized.")
        results = await asyncio.to_thread(
            state.ingestion_pipeline.ingest_corpus_from_manifest,
            state.settings.corpus_manifest_path,
            state.settings.corpus_dir,
        )
        return {
            "document_count": len(results),
            "total_chunks": sum(r.chunk_count for r in results),
            "table_chunks": sum(r.table_chunk_count for r in results),
            "supersession_links": sum(1 for r in results if r.supersedes_doc_id is not None),
        }

    return app


async def serve(settings: Settings) -> None:
    """Start gRPC server (50051) and FastAPI/uvicorn server (8001) concurrently."""
    state = WorkerState(settings)
    await asyncio.to_thread(state.initialize)
    assert state.embedder is not None
    assert state.reranker is not None
    assert state.ingestion_pipeline is not None

    grpc_server = grpc.aio.server(
        options=[
            ("grpc.max_receive_message_length", 32 * 1024 * 1024),
            ("grpc.max_send_message_length", 32 * 1024 * 1024),
        ]
    )
    servicer = RagWorkerServicer(
        settings=settings,
        db=state.db,
        embedder=state.embedder,
        reranker=state.reranker,
        llm_client=state.llm_client,
        ingestion_pipeline=state.ingestion_pipeline,
    )
    docmind_pb2_grpc.add_RagWorkerServicer_to_server(servicer, grpc_server)  # type: ignore[no-untyped-call]
    grpc_bind = f"[::]:{settings.rag_worker_grpc_port}"
    grpc_server.add_insecure_port(grpc_bind)
    await grpc_server.start()
    state.grpc_server = grpc_server
    logger.info("gRPC RagWorker listening on %s", grpc_bind)

    app = create_app(state)
    uvi_config = uvicorn.Config(
        app=app,
        host="0.0.0.0",
        port=settings.rag_worker_http_port,
        log_level=settings.log_level.lower(),
        access_log=False,
    )
    uvi_server = uvicorn.Server(uvi_config)

    stop_event = asyncio.Event()

    def _request_stop() -> None:
        stop_event.set()
        uvi_server.should_exit = True

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        with suppress(NotImplementedError):
            loop.add_signal_handler(sig, _request_stop)

    logger.info("FastAPI admin/metrics listening on 0.0.0.0:%d", settings.rag_worker_http_port)
    try:
        await uvi_server.serve()
    finally:
        await grpc_server.stop(grace=5)
        state.shutdown()


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    )
    asyncio.run(serve(settings))


if __name__ == "__main__":
    main()
