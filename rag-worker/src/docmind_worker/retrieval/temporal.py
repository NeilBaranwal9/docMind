"""Temporal supersession detection and RLS-authorized clause-level policy diffs."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from datetime import date
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from docmind_worker.config import Settings
from docmind_worker.db import DatabaseManager
from docmind_worker.retrieval.hybrid_search import RetrievedChunk


@dataclass(frozen=True)
class SupersededCandidateInfo:
    """Lightweight info about a superseded chunk for Retrieval X-Ray transparency."""

    chunk_id: str
    document_id: str
    doc_code: str
    version: str
    section_header: str
    page_number: int
    bbox_json: str
    vector_sim: float


@dataclass(frozen=True)
class SupersessionAlertResult:
    """Structured supersession alert matching proto SupersessionAlert."""

    detected: bool = False
    old_doc_id: str = ""
    old_doc_code: str = ""
    old_version: str = ""
    old_effective_range: str = ""
    old_excerpt: str = ""
    new_doc_id: str = ""
    new_doc_code: str = ""
    new_version: str = ""
    new_effective_range: str = ""
    new_excerpt: str = ""
    diff_lines: list[str] = field(default_factory=list)
    superseded_xray: list[SupersededCandidateInfo] = field(default_factory=list)


@dataclass(frozen=True)
class PolicyDiffLine:
    """Single line of a structured policy version diff."""

    kind: str  # "header" | "context" | "removed" | "added"
    text: str
    old_line: int | None
    new_line: int | None


@dataclass(frozen=True)
class PolicyDiffResult:
    """Full diff between two RLS-visible document versions."""

    old_doc_id: str
    old_doc_code: str
    old_version: str
    old_title: str
    old_effective_range: str
    new_doc_id: str
    new_doc_code: str
    new_version: str
    new_title: str
    new_effective_range: str
    diff_lines: list[PolicyDiffLine]
    unified_diff: str


def _format_effective_range(eff_from: date | str, eff_to: date | str | None) -> str:
    start = eff_from.isoformat() if isinstance(eff_from, date) else str(eff_from)
    if eff_to is None or str(eff_to).strip() == "":
        return f"{start} → Present"
    end = eff_to.isoformat() if isinstance(eff_to, date) else str(eff_to)
    return f"{start} to {end}"


def _build_unified_diff_lines(
    old_text: str,
    new_text: str,
    old_label: str,
    new_label: str,
) -> list[str]:
    old_lines = [line.strip() for line in old_text.splitlines() if line.strip()]
    new_lines = [line.strip() for line in new_text.splitlines() if line.strip()]
    diff = list(
        difflib.unified_diff(
            old_lines,
            new_lines,
            fromfile=old_label,
            tofile=new_label,
            lineterm="",
            n=2,
        )
    )
    return diff


def _parse_structured_diff(unified_lines: list[str]) -> list[PolicyDiffLine]:
    result: list[PolicyDiffLine] = []
    old_ln = 0
    new_ln = 0
    for line in unified_lines:
        if line.startswith(("---", "+++")):
            result.append(PolicyDiffLine(kind="header", text=line, old_line=None, new_line=None))
        elif line.startswith("@@"):
            # Parse @@ -a,b +c,d @@
            parts = line.split()
            if len(parts) >= 3:
                try:
                    old_start = parts[1].lstrip("-").split(",")[0]
                    new_start = parts[2].lstrip("+").split(",")[0]
                    old_ln = int(old_start) - 1
                    new_ln = int(new_start) - 1
                except ValueError:
                    pass
            result.append(PolicyDiffLine(kind="header", text=line, old_line=None, new_line=None))
        elif line.startswith("-"):
            old_ln += 1
            result.append(PolicyDiffLine(kind="removed", text=line[1:], old_line=old_ln, new_line=None))
        elif line.startswith("+"):
            new_ln += 1
            result.append(PolicyDiffLine(kind="added", text=line[1:], old_line=None, new_line=new_ln))
        else:
            old_ln += 1
            new_ln += 1
            text = line[1:] if line.startswith(" ") else line
            result.append(PolicyDiffLine(kind="context", text=text, old_line=old_ln, new_line=new_ln))
    return result


def detect_supersession(
    *,
    db: DatabaseManager,
    settings: Settings,
    tenant_id: str,
    user_role: str,
    query_embedding: NDArray[np.float32],
    as_of_date: date,
    active_top_chunks: list[RetrievedChunk],
) -> SupersessionAlertResult:
    """Detect whether expired/superseded RLS-visible clauses match the current query."""
    vec = np.asarray(query_embedding, dtype=np.float32)
    with db.rls_transaction(tenant_id, user_role) as conn:
        rows = conn.execute(
            """
            SELECT *
            FROM find_superseded_matches(%s, %s, %s, %s)
            """,
            (vec, as_of_date, settings.supersession_min_sim, 5),
        ).fetchall()

        if not rows:
            return SupersessionAlertResult(detected=False)

        superseded_xray = [
            SupersededCandidateInfo(
                chunk_id=str(r["old_chunk_id"]),
                document_id=str(r["old_doc_id"]),
                doc_code=str(r["old_doc_code"]),
                version=str(r["old_version"]),
                section_header=str(r["old_section_header"]),
                page_number=int(r["old_page_number"]),
                bbox_json=r["old_bbox"] if isinstance(r["old_bbox"], str) else json.dumps(r["old_bbox"]),
                vector_sim=float(r["vector_sim"]),
            )
            for r in rows
        ]

        active_doc_codes = {c.doc_code for c in active_top_chunks}
        # Prefer a superseded match whose replacement doc is cited in active top chunks
        chosen = None
        for r in rows:
            if r.get("new_doc_id") is not None and str(r.get("new_doc_code")) in active_doc_codes:
                chosen = r
                break
        if chosen is None:
            for r in rows:
                if r.get("new_doc_id") is not None:
                    chosen = r
                    break
        if chosen is None:
            chosen = rows[0]

        old_doc_id = str(chosen["old_doc_id"])
        old_doc_code = str(chosen["old_doc_code"])
        old_version = str(chosen["old_version"])
        old_eff = _format_effective_range(chosen["old_effective_from"], chosen.get("old_effective_to"))
        old_excerpt = str(chosen["old_excerpt"]).strip()

        new_doc_id_raw = chosen.get("new_doc_id")
        new_doc_id = str(new_doc_id_raw) if new_doc_id_raw else ""
        new_doc_code = str(chosen["new_doc_code"]) if chosen.get("new_doc_code") else ""
        new_version = str(chosen["new_version"]) if chosen.get("new_version") else ""
        new_eff = (
            _format_effective_range(chosen["new_effective_from"], chosen.get("new_effective_to"))
            if chosen.get("new_effective_from")
            else ""
        )

        # Gather document text for clean clause diff when a superseding active doc exists
        new_excerpt = ""
        diff_lines: list[str] = []
        if new_doc_id:
            matching_active = next(
                (c for c in active_top_chunks if c.document_id == new_doc_id),
                None,
            )
            if matching_active is not None:
                new_excerpt = matching_active.content.strip()

            old_chunks = conn.execute(
                """
                SELECT section_header, content
                FROM chunks
                WHERE document_id = %s
                ORDER BY chunk_index ASC
                """,
                (UUID(old_doc_id),),
            ).fetchall()
            new_chunks = conn.execute(
                """
                SELECT section_header, content
                FROM chunks
                WHERE document_id = %s
                ORDER BY chunk_index ASC
                """,
                (UUID(new_doc_id),),
            ).fetchall()

            old_full = "\n".join(f"[{r['section_header']}] {r['content']}" for r in old_chunks)
            new_full = "\n".join(f"[{r['section_header']}] {r['content']}" for r in new_chunks)
            if not new_excerpt and new_chunks:
                new_excerpt = str(new_chunks[0]["content"]).strip()

            diff_lines = _build_unified_diff_lines(
                old_full,
                new_full,
                f"{old_doc_code} {old_version} ({old_eff})",
                f"{new_doc_code} {new_version} ({new_eff})",
            )

    return SupersessionAlertResult(
        detected=True,
        old_doc_id=old_doc_id,
        old_doc_code=old_doc_code,
        old_version=old_version,
        old_effective_range=old_eff,
        old_excerpt=old_excerpt[:500],
        new_doc_id=new_doc_id,
        new_doc_code=new_doc_code,
        new_version=new_version,
        new_effective_range=new_eff,
        new_excerpt=new_excerpt[:500],
        diff_lines=diff_lines,
        superseded_xray=superseded_xray,
    )


def compute_policy_diff(
    *,
    db: DatabaseManager,
    tenant_id: str,
    user_role: str,
    old_doc_id: str,
    new_doc_id: str,
) -> PolicyDiffResult:
    """Compute a clause-level diff strictly for two RLS-visible documents."""
    old_uuid = UUID(old_doc_id.strip())
    new_uuid = UUID(new_doc_id.strip())

    with db.rls_transaction(tenant_id, user_role) as conn:
        old_doc = conn.execute(
            """
            SELECT id, doc_code, version, title, effective_from, effective_to
            FROM documents
            WHERE id = %s
            """,
            (old_uuid,),
        ).fetchone()
        new_doc = conn.execute(
            """
            SELECT id, doc_code, version, title, effective_from, effective_to
            FROM documents
            WHERE id = %s
            """,
            (new_uuid,),
        ).fetchone()

        if old_doc is None or new_doc is None:
            raise PermissionError(
                f"One or both documents ({old_doc_id}, {new_doc_id}) are not accessible "
                f"for tenant '{tenant_id}' role '{user_role}'."
            )

        old_chunks = conn.execute(
            "SELECT section_header, content FROM chunks WHERE document_id = %s ORDER BY chunk_index ASC",
            (old_uuid,),
        ).fetchall()
        new_chunks = conn.execute(
            "SELECT section_header, content FROM chunks WHERE document_id = %s ORDER BY chunk_index ASC",
            (new_uuid,),
        ).fetchall()

    old_eff = _format_effective_range(old_doc["effective_from"], old_doc.get("effective_to"))
    new_eff = _format_effective_range(new_doc["effective_from"], new_doc.get("effective_to"))
    old_text = "\n".join(f"[{r['section_header']}] {r['content']}" for r in old_chunks)
    new_text = "\n".join(f"[{r['section_header']}] {r['content']}" for r in new_chunks)

    unified_lines = _build_unified_diff_lines(
        old_text,
        new_text,
        f"{old_doc['doc_code']} {old_doc['version']} ({old_eff})",
        f"{new_doc['doc_code']} {new_doc['version']} ({new_eff})",
    )
    structured = _parse_structured_diff(unified_lines)

    return PolicyDiffResult(
        old_doc_id=str(old_doc["id"]),
        old_doc_code=str(old_doc["doc_code"]),
        old_version=str(old_doc["version"]),
        old_title=str(old_doc["title"]),
        old_effective_range=old_eff,
        new_doc_id=str(new_doc["id"]),
        new_doc_code=str(new_doc["doc_code"]),
        new_version=str(new_doc["version"]),
        new_title=str(new_doc["title"]),
        new_effective_range=new_eff,
        diff_lines=structured,
        unified_diff="\n".join(unified_lines),
    )
