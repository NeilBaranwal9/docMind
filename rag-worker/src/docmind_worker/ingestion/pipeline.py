"""End-to-end ingestion pipeline: PDF parse -> chunk -> embed -> Postgres + supersession linking."""

from __future__ import annotations

import argparse
import json
import logging
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import numpy as np
from psycopg.types.json import Jsonb

from docmind_worker.config import Settings, get_settings
from docmind_worker.db import DatabaseManager
from docmind_worker.ingestion.chunker import chunk_document
from docmind_worker.ingestion.parser import LayoutPdfParser
from docmind_worker.retrieval.embedder import Embedder, create_embedder

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestResult:
    """Summary returned after persisting a single PDF document."""

    document_id: str
    doc_code: str
    version: str
    page_count: int
    chunk_count: int
    table_chunk_count: int
    parser_backend: str
    supersedes_doc_id: str | None
    status: str  # "INGESTED" | "UPDATED"


def _parse_iso_date(raw: str | None) -> date | None:
    if raw is None:
        return None
    stripped = raw.strip()
    if not stripped:
        return None
    return date.fromisoformat(stripped)


def _resolve_supersedes_ref(
    conn: Any,
    tenant_id: str,
    supersedes_ref: str | None,
) -> UUID | None:
    """Resolve a manifest reference such as 'POL-HR-001-v1' or UUID to a documents.id UUID."""
    if not supersedes_ref:
        return None
    ref = supersedes_ref.strip()
    if not ref:
        return None

    # Direct UUID lookup first
    try:
        uid = UUID(ref)
        row = conn.execute(
            "SELECT id FROM documents WHERE tenant_id = %s AND id = %s",
            (tenant_id, uid),
        ).fetchone()
        if row:
            return UUID(str(row["id"]))
    except ValueError:
        pass

    # Match filename stem or '{doc_code}-{version}'
    if "-" in ref:
        doc_code, version = ref.rsplit("-", 1)
        row = conn.execute(
            """
            SELECT id FROM documents
            WHERE tenant_id = %s AND doc_code = %s AND version = %s
            """,
            (tenant_id, doc_code, version),
        ).fetchone()
        if row:
            return UUID(str(row["id"]))

    row = conn.execute(
        "SELECT id FROM documents WHERE tenant_id = %s AND filename = %s",
        (tenant_id, f"{ref}.pdf" if not ref.endswith(".pdf") else ref),
    ).fetchone()
    if row:
        return UUID(str(row["id"]))

    raise LookupError(f"Could not resolve supersedes reference '{supersedes_ref}' for tenant '{tenant_id}'.")


class IngestionPipeline:
    """Coordinates PDF parsing, chunking, embedding, and atomic admin persistence."""

    def __init__(self, db: DatabaseManager, embedder: Embedder, settings: Settings) -> None:
        self._db = db
        self._embedder = embedder
        self._settings = settings
        self._parser = LayoutPdfParser(use_docling=settings.use_docling)

    def ingest_document(
        self,
        *,
        tenant_id: str,
        doc_code: str,
        version: str,
        title: str,
        category: str,
        access_roles: list[str],
        effective_from: str,
        effective_to: str | None,
        pdf_path: Path,
        filename: str | None = None,
        storage_path: str | None = None,
        supersedes_ref: str | None = None,
    ) -> IngestResult:
        """Parse, chunk, embed, and atomically persist one PDF document."""
        if not access_roles:
            raise ValueError(f"access_roles must be non-empty for {doc_code} {version}.")

        eff_from_date = date.fromisoformat(effective_from.strip())
        eff_to_date = _parse_iso_date(effective_to)
        if eff_to_date is not None and eff_to_date < eff_from_date:
            raise ValueError(
                f"effective_to ({eff_to_date}) cannot precede effective_from ({eff_from_date}) "
                f"for {doc_code} {version}."
            )

        parsed = self._parser.parse(pdf_path)
        chunks = chunk_document(
            parsed,
            doc_code=doc_code,
            version=version,
            title=title,
            effective_from=eff_from_date.isoformat(),
            effective_to=eff_to_date.isoformat() if eff_to_date else None,
        )

        # Validate every chunk bbox before touching DB
        for ch in chunks:
            if not ch.bbox.is_valid():
                raise ValueError(f"Invalid bbox detected on {doc_code} {version} chunk {ch.chunk_index}: {ch.bbox}")

        embeddings = self._embedder.embed_documents([ch.embed_text for ch in chunks])
        if len(embeddings) != len(chunks):
            raise RuntimeError("Embedding count mismatch with chunk count.")

        stored_filename = filename or pdf_path.name
        stored_path = storage_path or str(pdf_path.as_posix())
        clean_roles = sorted({r.strip().lower() for r in access_roles if r.strip()})

        with self._db.admin_transaction() as conn:
            supersedes_uuid = _resolve_supersedes_ref(conn, tenant_id, supersedes_ref)

            existing = conn.execute(
                """
                SELECT id FROM documents
                WHERE tenant_id = %s AND doc_code = %s AND version = %s
                """,
                (tenant_id, doc_code, version),
            ).fetchone()
            status = "UPDATED" if existing else "INGESTED"

            doc_row = conn.execute(
                """
                INSERT INTO documents (
                    tenant_id, doc_code, version, title, filename, storage_path,
                    category, access_roles, effective_from, effective_to,
                    supersedes_doc_id, page_count
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, doc_code, version) DO UPDATE SET
                    title = EXCLUDED.title,
                    filename = EXCLUDED.filename,
                    storage_path = EXCLUDED.storage_path,
                    category = EXCLUDED.category,
                    access_roles = EXCLUDED.access_roles,
                    effective_from = EXCLUDED.effective_from,
                    effective_to = EXCLUDED.effective_to,
                    supersedes_doc_id = EXCLUDED.supersedes_doc_id,
                    page_count = EXCLUDED.page_count
                RETURNING id
                """,
                (
                    tenant_id,
                    doc_code,
                    version,
                    title,
                    stored_filename,
                    stored_path,
                    category,
                    clean_roles,
                    eff_from_date,
                    eff_to_date,
                    supersedes_uuid,
                    parsed.page_count,
                ),
            ).fetchone()
            assert doc_row is not None
            doc_uuid = UUID(str(doc_row["id"]))

            # Replace chunks atomically for idempotent re-ingestion
            conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc_uuid,))
            for ch, vec in zip(chunks, embeddings, strict=True):
                vec_arr = np.asarray(vec, dtype=np.float32)
                if vec_arr.shape != (self._settings.embedding_dim,):
                    raise ValueError(
                        f"Expected embedding dim {self._settings.embedding_dim}, got {vec_arr.shape}."
                    )
                conn.execute(
                    """
                    INSERT INTO chunks (
                        tenant_id, document_id, chunk_index, section_header,
                        content, content_type, page_number, bbox,
                        access_roles, effective_from, effective_to, embedding
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        tenant_id,
                        doc_uuid,
                        ch.chunk_index,
                        ch.section_header,
                        ch.content,
                        ch.content_type,
                        ch.page_number,
                        Jsonb(ch.bbox.to_dict()),
                        clean_roles,
                        eff_from_date,
                        eff_to_date,
                        vec_arr,
                    ),
                )

        table_count = sum(1 for ch in chunks if ch.content_type == "table")
        logger.info(
            "%s %s %s: pages=%d chunks=%d tables=%d backend=%s supersedes=%s",
            status,
            doc_code,
            version,
            parsed.page_count,
            len(chunks),
            table_count,
            parsed.parser_backend,
            str(supersedes_uuid) if supersedes_uuid else "NONE",
        )
        return IngestResult(
            document_id=str(doc_uuid),
            doc_code=doc_code,
            version=version,
            page_count=parsed.page_count,
            chunk_count=len(chunks),
            table_chunk_count=table_count,
            parser_backend=parsed.parser_backend,
            supersedes_doc_id=str(supersedes_uuid) if supersedes_uuid else None,
            status=status,
        )

    def _document_is_ingested(self, tenant_id: str, doc_code: str, version: str) -> bool:
        with self._db.admin_transaction() as conn:
            row = conn.execute(
                """
                SELECT (SELECT count(*)::int FROM chunks c WHERE c.document_id = d.id) AS chunk_count
                FROM documents d
                WHERE d.tenant_id = %s AND d.doc_code = %s AND d.version = %s
                """,
                (tenant_id, doc_code, version),
            ).fetchone()
        return bool(row and int(row["chunk_count"]) > 0)

    def ingest_corpus_from_manifest(
        self,
        manifest_path: Path,
        pdf_dir: Path | None = None,
        *,
        skip_existing: bool = False,
    ) -> list[IngestResult]:
        """Ingest all documents from manifest.json in supersession-safe topological order."""
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        docs: list[dict[str, Any]] = list(raw["documents"])
        tenant_default = str(raw.get("tenant_id", self._settings.tenant_id))

        base_dir = pdf_dir or (manifest_path.parent / "pdfs")
        if not base_dir.exists() or not any(base_dir.glob("*.pdf")):
            base_dir = manifest_path.parent

        # Ingest base versions before amendments so supersedes_doc_id always resolves cleanly
        ordered_docs = sorted(docs, key=lambda d: (1 if d.get("supersedes") else 0, str(d["doc_code"]), str(d["version"])))
        results: list[IngestResult] = []
        for entry in ordered_docs:
            filename = str(entry["filename"])
            pdf_path = base_dir / filename
            if not pdf_path.exists():
                raise FileNotFoundError(f"Corpus PDF missing: {pdf_path}")
            tenant_id = str(entry.get("tenant_id", tenant_default))
            doc_code = str(entry["doc_code"])
            version = str(entry["version"])
            if skip_existing and self._document_is_ingested(tenant_id, doc_code, version):
                logger.info("SKIPPED %s %s (already ingested with chunks)", doc_code, version)
                results.append(
                    IngestResult(
                        document_id="EXISTING",
                        doc_code=doc_code,
                        version=version,
                        page_count=int(entry.get("page_count", 0)),
                        chunk_count=0,
                        table_chunk_count=0,
                        parser_backend="skipped",
                        supersedes_doc_id=None,
                        status="SKIPPED",
                    )
                )
                continue
            rel_storage = f"corpus/pdfs/{filename}"
            res = self.ingest_document(
                tenant_id=tenant_id,
                doc_code=doc_code,
                version=version,
                title=str(entry["title"]),
                category=str(entry["category"]),
                access_roles=[str(r) for r in entry["access_roles"]],
                effective_from=str(entry["effective_from"]),
                effective_to=str(entry["effective_to"]) if entry.get("effective_to") else None,
                pdf_path=pdf_path,
                filename=filename,
                storage_path=rel_storage,
                supersedes_ref=str(entry["supersedes"]) if entry.get("supersedes") else None,
            )
            results.append(res)
        return results


def cli_main() -> None:
    """CLI entrypoint for ingesting the corpus manifest into PostgreSQL."""
    parser = argparse.ArgumentParser(description="Ingest DocMind compliance corpus PDFs into Postgres + pgvector.")
    parser.add_argument("--manifest", type=Path, default=None, help="Path to corpus manifest.json")
    parser.add_argument("--pdf-dir", type=Path, default=None, help="Directory holding corpus PDFs")
    parser.add_argument("--skip-existing", action="store_true", help="Skip documents already ingested with chunks (idempotent startup seeder)")
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))

    manifest_path = args.manifest or settings.corpus_manifest_path
    db = DatabaseManager(settings)
    db.open(verify_app_role=True)
    try:
        embedder = create_embedder(settings)
        pipeline = IngestionPipeline(db, embedder, settings)
        results = pipeline.ingest_corpus_from_manifest(
            manifest_path,
            pdf_dir=args.pdf_dir,
            skip_existing=bool(args.skip_existing),
        )

        print(f"{'DOC CODE':18s} {'VER':4s} {'PAGES':5s} {'CHUNKS':6s} {'TABLES':6s} {'BACKEND':16s} {'SUPERSEDES':36s} {'STATUS'}")
        print("-" * 108)
        for r in results:
            print(
                f"{r.doc_code:18s} {r.version:4s} {r.page_count:5d} {r.chunk_count:6d} "
                f"{r.table_chunk_count:6d} {r.parser_backend:16s} {(r.supersedes_doc_id or 'NONE'):36s} {r.status}"
            )
        total_chunks = sum(r.chunk_count for r in results)
        total_tables = sum(r.table_chunk_count for r in results)
        superseded_links = sum(1 for r in results if r.supersedes_doc_id is not None)
        print("-" * 108)
        print(
            f"TOTAL: docs={len(results)} chunks={total_chunks} table_chunks={total_tables} "
            f"supersession_links={superseded_links}"
        )
    finally:
        db.close()


if __name__ == "__main__":
    cli_main()
