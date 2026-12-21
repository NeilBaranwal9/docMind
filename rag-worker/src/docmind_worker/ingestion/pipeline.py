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
from docmind_worker.ingestion.chunker import DocumentChunk, chunk_document
from docmind_worker.ingestion.parser import LayoutPdfParser
from docmind_worker.retrieval.embedder import Embedder, create_embedder

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class IngestResult:
    document_id: str
    doc_code: str
    version: str
    page_count: int
    chunk_count: int
    table_chunk_count: int
    parser_backend: str
    supersedes_doc_id: str | None
    status: str  # "INGESTED" | "UPDATED" | "SKIPPED"


def _parse_iso_date(raw: str | None) -> date | None:
    stripped = raw.strip() if raw else ""
    return date.fromisoformat(stripped) if stripped else None


def _lookup_supersedes_by_uuid(conn: Any, tenant_id: str, ref: str) -> UUID | None:
    try:
        uid = UUID(ref)
    except ValueError:
        return None
    row = conn.execute("SELECT id FROM documents WHERE tenant_id = %s AND id = %s", (tenant_id, uid)).fetchone()
    return UUID(str(row["id"])) if row else None


def _lookup_supersedes_by_code(conn: Any, tenant_id: str, ref: str) -> UUID | None:
    if "-" not in ref:
        return None
    doc_code, version = ref.rsplit("-", 1)
    row = conn.execute(
        "SELECT id FROM documents WHERE tenant_id = %s AND doc_code = %s AND version = %s",
        (tenant_id, doc_code, version),
    ).fetchone()
    return UUID(str(row["id"])) if row else None


def _resolve_supersedes_ref(conn: Any, tenant_id: str, supersedes_ref: str | None) -> UUID | None:
    ref = supersedes_ref.strip() if supersedes_ref else ""
    if not ref:
        return None
    found = _lookup_supersedes_by_uuid(conn, tenant_id, ref) or _lookup_supersedes_by_code(conn, tenant_id, ref)
    if found is not None:
        return found
    fname = ref if ref.endswith(".pdf") else f"{ref}.pdf"
    row = conn.execute("SELECT id FROM documents WHERE tenant_id = %s AND filename = %s", (tenant_id, fname)).fetchone()
    if row:
        return UUID(str(row["id"]))
    raise LookupError(f"Could not resolve supersedes reference '{supersedes_ref}' for tenant '{tenant_id}'.")


@dataclass(frozen=True)
class IngestMeta:
    doc_code: str
    version: str
    access_roles: list[str]
    effective_from: str
    effective_to: str | None


def _validate_ingest_inputs(meta: IngestMeta) -> tuple[date, date | None, list[str]]:
    clean_roles = sorted({r.strip().lower() for r in meta.access_roles if r.strip()})
    if not clean_roles:
        raise ValueError(f"access_roles must be non-empty for {meta.doc_code} {meta.version}.")
    eff_from = date.fromisoformat(meta.effective_from.strip())
    eff_to = _parse_iso_date(meta.effective_to)
    if eff_to is not None and eff_to < eff_from:
        raise ValueError(
            f"effective_to ({eff_to}) cannot precede effective_from ({eff_from}) for {meta.doc_code} {meta.version}."
        )
    return eff_from, eff_to, clean_roles


def _build_chunk_rows(
    *,
    tenant_id: str,
    doc_uuid: UUID,
    chunks: list[DocumentChunk],
    embeddings: list[np.ndarray[Any, np.dtype[np.float32]]],
    expected_dim: int,
    clean_roles: list[str],
    eff_from: date,
    eff_to: date | None,
) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    for ch, vec in zip(chunks, embeddings, strict=True):
        vec_arr = np.asarray(vec, dtype=np.float32)
        if vec_arr.shape != (expected_dim,):
            raise ValueError(f"Expected embedding dim {expected_dim}, got {vec_arr.shape}.")
        rows.append(
            (
                tenant_id, doc_uuid, ch.chunk_index, ch.section_header, ch.content,
                ch.content_type, ch.page_number, Jsonb(ch.bbox.to_dict()),
                clean_roles, eff_from, eff_to, vec_arr,
            )
        )
    return rows


def _persist_chunks(
    conn: Any,
    *,
    tenant_id: str,
    doc_uuid: UUID,
    chunks: list[DocumentChunk],
    embeddings: list[np.ndarray[Any, np.dtype[np.float32]]],
    expected_dim: int,
    clean_roles: list[str],
    eff_from: date,
    eff_to: date | None,
) -> None:
    rows = _build_chunk_rows(
        tenant_id=tenant_id, doc_uuid=doc_uuid, chunks=chunks, embeddings=embeddings,
        expected_dim=expected_dim, clean_roles=clean_roles, eff_from=eff_from, eff_to=eff_to,
    )
    conn.execute("DELETE FROM chunks WHERE document_id = %s", (doc_uuid,))
    if not rows:
        return
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO chunks (
                tenant_id, document_id, chunk_index, section_header, content, content_type,
                page_number, bbox, access_roles, effective_from, effective_to, embedding
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            rows,
        )


class IngestionPipeline:
    """Coordinates PDF parsing, chunking, embedding, and atomic admin persistence."""

    def __init__(self, db: DatabaseManager, embedder: Embedder, settings: Settings) -> None:
        self._db = db
        self._embedder = embedder
        self._settings = settings
        self._parser = LayoutPdfParser(use_docling=settings.use_docling)

    def _validate_and_embed(
        self,
        *,
        doc_code: str,
        version: str,
        title: str,
        eff_from: date,
        eff_to: date | None,
        pdf_path: Path,
    ) -> tuple[int, str, list[DocumentChunk], list[np.ndarray[Any, np.dtype[np.float32]]]]:
        parsed = self._parser.parse(pdf_path)
        chunks = chunk_document(
            parsed, doc_code=doc_code, version=version, title=title,
            effective_from=eff_from.isoformat(), effective_to=eff_to.isoformat() if eff_to else None,
        )
        invalid = next((ch for ch in chunks if not ch.bbox.is_valid()), None)
        if invalid is not None:
            raise ValueError(f"Invalid bbox detected on {doc_code} {version} chunk {invalid.chunk_index}: {invalid.bbox}")
        embeddings = self._embedder.embed_documents([ch.embed_text for ch in chunks])
        if len(embeddings) != len(chunks):
            raise RuntimeError("Embedding count mismatch with chunk count.")
        return parsed.page_count, parsed.parser_backend, chunks, embeddings

    def _upsert_document_tx(
        self,
        *,
        tenant_id: str,
        doc_code: str,
        version: str,
        title: str,
        category: str,
        clean_roles: list[str],
        eff_from: date,
        eff_to: date | None,
        filename: str,
        storage_path: str,
        supersedes_ref: str | None,
        page_count: int,
        chunks: list[DocumentChunk],
        embeddings: list[np.ndarray[Any, np.dtype[np.float32]]],
    ) -> tuple[UUID, UUID | None, str]:
        with self._db.admin_transaction() as conn:
            supersedes_uuid = _resolve_supersedes_ref(conn, tenant_id, supersedes_ref)
            existing = conn.execute(
                "SELECT id FROM documents WHERE tenant_id = %s AND doc_code = %s AND version = %s",
                (tenant_id, doc_code, version),
            ).fetchone()
            status = "UPDATED" if existing else "INGESTED"
            doc_row = conn.execute(
                """
                INSERT INTO documents (
                    tenant_id, doc_code, version, title, filename, storage_path,
                    category, access_roles, effective_from, effective_to, supersedes_doc_id, page_count
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (tenant_id, doc_code, version) DO UPDATE SET
                    title = EXCLUDED.title, filename = EXCLUDED.filename, storage_path = EXCLUDED.storage_path,
                    category = EXCLUDED.category, access_roles = EXCLUDED.access_roles,
                    effective_from = EXCLUDED.effective_from, effective_to = EXCLUDED.effective_to,
                    supersedes_doc_id = EXCLUDED.supersedes_doc_id, page_count = EXCLUDED.page_count
                RETURNING id
                """,
                (tenant_id, doc_code, version, title, filename, storage_path, category, clean_roles, eff_from, eff_to, supersedes_uuid, page_count),
            ).fetchone()
            assert doc_row is not None
            doc_uuid = UUID(str(doc_row["id"]))
            _persist_chunks(
                conn, tenant_id=tenant_id, doc_uuid=doc_uuid, chunks=chunks, embeddings=embeddings,
                expected_dim=self._settings.embedding_dim, clean_roles=clean_roles, eff_from=eff_from, eff_to=eff_to,
            )
        return doc_uuid, supersedes_uuid, status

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
        eff_from, eff_to, clean_roles = _validate_ingest_inputs(
            IngestMeta(doc_code, version, access_roles, effective_from, effective_to)
        )
        page_count, backend, chunks, embeddings = self._validate_and_embed(
            doc_code=doc_code, version=version, title=title, eff_from=eff_from, eff_to=eff_to, pdf_path=pdf_path
        )
        doc_uuid, supersedes_uuid, status = self._upsert_document_tx(
            tenant_id=tenant_id, doc_code=doc_code, version=version, title=title, category=category,
            clean_roles=clean_roles, eff_from=eff_from, eff_to=eff_to,
            filename=filename or pdf_path.name, storage_path=storage_path or str(pdf_path.as_posix()),
            supersedes_ref=supersedes_ref, page_count=page_count, chunks=chunks, embeddings=embeddings,
        )
        table_count = sum(1 for ch in chunks if ch.content_type == "table")
        sup_str = str(supersedes_uuid) if supersedes_uuid else None
        logger.info("%s %s %s: pages=%d chunks=%d tables=%d backend=%s supersedes=%s", status, doc_code, version, page_count, len(chunks), table_count, backend, sup_str or "NONE")
        return IngestResult(str(doc_uuid), doc_code, version, page_count, len(chunks), table_count, backend, sup_str, status)

    def _document_is_ingested(self, tenant_id: str, doc_code: str, version: str) -> bool:
        with self._db.admin_transaction() as conn:
            row = conn.execute(
                "SELECT (SELECT count(*)::int FROM chunks c WHERE c.document_id = d.id) AS chunk_count FROM documents d WHERE d.tenant_id = %s AND d.doc_code = %s AND d.version = %s",
                (tenant_id, doc_code, version),
            ).fetchone()
        return bool(row and int(row["chunk_count"]) > 0)

    def _ingest_manifest_entry(self, entry: dict[str, Any], base_dir: Path, tenant_default: str, skip_existing: bool) -> IngestResult:
        filename = str(entry["filename"])
        pdf_path = base_dir / filename
        if not pdf_path.exists():
            raise FileNotFoundError(f"Corpus PDF missing: {pdf_path}")
        tenant_id, doc_code, version = str(entry.get("tenant_id", tenant_default)), str(entry["doc_code"]), str(entry["version"])
        if skip_existing and self._document_is_ingested(tenant_id, doc_code, version):
            logger.info("SKIPPED %s %s (already ingested with chunks)", doc_code, version)
            return IngestResult("EXISTING", doc_code, version, int(entry.get("page_count", 0)), 0, 0, "skipped", None, "SKIPPED")
        return self.ingest_document(
            tenant_id=tenant_id, doc_code=doc_code, version=version, title=str(entry["title"]), category=str(entry["category"]),
            access_roles=[str(r) for r in entry["access_roles"]], effective_from=str(entry["effective_from"]),
            effective_to=str(entry["effective_to"]) if entry.get("effective_to") else None,
            pdf_path=pdf_path, filename=filename, storage_path=f"corpus/pdfs/{filename}",
            supersedes_ref=str(entry["supersedes"]) if entry.get("supersedes") else None,
        )

    def ingest_corpus_from_manifest(self, manifest_path: Path, pdf_dir: Path | None = None, *, skip_existing: bool = False) -> list[IngestResult]:
        raw = json.loads(manifest_path.read_text(encoding="utf-8"))
        tenant_default = str(raw.get("tenant_id", self._settings.tenant_id))
        base_dir = pdf_dir or (manifest_path.parent / "pdfs")
        if not base_dir.exists() or not any(base_dir.glob("*.pdf")):
            base_dir = manifest_path.parent
        ordered = sorted(raw["documents"], key=lambda d: (1 if d.get("supersedes") else 0, str(d["doc_code"]), str(d["version"])))
        return [self._ingest_manifest_entry(entry, base_dir, tenant_default, skip_existing) for entry in ordered]


def cli_main() -> None:
    parser = argparse.ArgumentParser(description="Ingest DocMind compliance corpus PDFs into Postgres + pgvector.")
    parser.add_argument("--manifest", type=Path, default=None)
    parser.add_argument("--pdf-dir", type=Path, default=None)
    parser.add_argument("--skip-existing", action="store_true")
    args = parser.parse_args()

    settings = get_settings()
    logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
    db = DatabaseManager(settings)
    db.open(verify_app_role=True)
    try:
        results = IngestionPipeline(db, create_embedder(settings), settings).ingest_corpus_from_manifest(args.manifest or settings.corpus_manifest_path, pdf_dir=args.pdf_dir, skip_existing=bool(args.skip_existing))
        print(f"{'DOC CODE':18s} {'VER':4s} {'PAGES':5s} {'CHUNKS':6s} {'TABLES':6s} {'BACKEND':16s} {'SUPERSEDES':36s} {'STATUS'}")
        print("-" * 108)
        for r in results:
            print(f"{r.doc_code:18s} {r.version:4s} {r.page_count:5d} {r.chunk_count:6d} {r.table_chunk_count:6d} {r.parser_backend:16s} {(r.supersedes_doc_id or 'NONE'):36s} {r.status}")
        print("-" * 108)
        print(f"TOTAL: docs={len(results)} chunks={sum(r.chunk_count for r in results)} table_chunks={sum(r.table_chunk_count for r in results)} supersession_links={sum(1 for r in results if r.supersedes_doc_id is not None)}")
    finally:
        db.close()


if __name__ == "__main__":
    cli_main()
