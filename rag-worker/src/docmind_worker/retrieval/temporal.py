"""Temporal supersession detection and RLS-authorized clause-level policy diffs."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any
from uuid import UUID

import numpy as np
from numpy.typing import NDArray

from docmind_worker.config import Settings
from docmind_worker.db import DatabaseManager
from docmind_worker.retrieval.hybrid_search import RetrievedChunk


@dataclass(frozen=True)
class SupersededCandidateInfo:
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
    kind: str  # "header" | "context" | "removed" | "added"
    text: str
    old_line: int | None
    new_line: int | None


@dataclass(frozen=True)
class PolicyDiffResult:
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


def _build_unified_diff_lines(old_text: str, new_text: str, old_label: str, new_label: str) -> list[str]:
    old_lines = [line.strip() for line in old_text.splitlines() if line.strip()]
    new_lines = [line.strip() for line in new_text.splitlines() if line.strip()]
    return list(difflib.unified_diff(old_lines, new_lines, fromfile=old_label, tofile=new_label, lineterm="", n=2))


def _parse_hunk_starts(line: str, old_ln: int, new_ln: int) -> tuple[int, int]:
    parts = line.split()
    if len(parts) < 3:
        return old_ln, new_ln
    try:
        return int(parts[1].lstrip("-").split(",")[0]) - 1, int(parts[2].lstrip("+").split(",")[0]) - 1
    except ValueError:
        return old_ln, new_ln


def _parse_structured_diff(unified_lines: list[str]) -> list[PolicyDiffLine]:
    result: list[PolicyDiffLine] = []
    old_ln = new_ln = 0
    for line in unified_lines:
        if line.startswith(("---", "+++")):
            result.append(PolicyDiffLine("header", line, None, None))
        elif line.startswith("@@"):
            old_ln, new_ln = _parse_hunk_starts(line, old_ln, new_ln)
            result.append(PolicyDiffLine("header", line, None, None))
        elif line.startswith("-"):
            old_ln += 1
            result.append(PolicyDiffLine("removed", line[1:], old_ln, None))
        elif line.startswith("+"):
            new_ln += 1
            result.append(PolicyDiffLine("added", line[1:], None, new_ln))
        else:
            old_ln += 1
            new_ln += 1
            result.append(PolicyDiffLine("context", line[1:] if line.startswith(" ") else line, old_ln, new_ln))
    return result


def _select_best_supersession_row(rows: list[dict[str, Any]], active_doc_codes: set[str]) -> dict[str, Any]:
    for row in rows:
        if row.get("new_doc_id") is not None and str(row.get("new_doc_code")) in active_doc_codes:
            return row
    for row in rows:
        if row.get("new_doc_id") is not None:
            return row
    return rows[0]


def _load_doc_text(conn: Any, doc_id: str) -> tuple[str, str]:
    chunks = conn.execute(
        "SELECT section_header, content FROM chunks WHERE document_id = %s ORDER BY chunk_index ASC",
        (UUID(doc_id),),
    ).fetchall()
    full_text = "\n".join(f"[{r['section_header']}] {r['content']}" for r in chunks)
    first_excerpt = str(chunks[0]["content"]).strip() if chunks else ""
    return full_text, first_excerpt


def _row_to_xray_info(r: dict[str, Any]) -> SupersededCandidateInfo:
    bbox_val = r["old_bbox"]
    return SupersededCandidateInfo(
        chunk_id=str(r["old_chunk_id"]),
        document_id=str(r["old_doc_id"]),
        doc_code=str(r["old_doc_code"]),
        version=str(r["old_version"]),
        section_header=str(r["old_section_header"]),
        page_number=int(r["old_page_number"]),
        bbox_json=bbox_val if isinstance(bbox_val, str) else json.dumps(bbox_val),
        vector_sim=float(r["vector_sim"]),
    )


def _str_or_empty(val: Any) -> str:
    return str(val) if val else ""


def _resolve_new_clause_diff(
    conn: Any,
    old_doc: tuple[str, str],
    new_doc: tuple[str, str],
    active_top_chunks: list[RetrievedChunk],
) -> tuple[str, list[str]]:
    old_doc_id, old_label = old_doc
    new_doc_id, new_label = new_doc
    if not new_doc_id:
        return "", []
    old_full, _ = _load_doc_text(conn, old_doc_id)
    new_full, fallback_excerpt = _load_doc_text(conn, new_doc_id)
    matched = next((c.content.strip() for c in active_top_chunks if c.document_id == new_doc_id), "")
    return matched or fallback_excerpt, _build_unified_diff_lines(old_full, new_full, old_label, new_label)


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
            "SELECT * FROM find_superseded_matches(%s, %s, %s, %s)",
            (vec, as_of_date, settings.supersession_min_sim, 5),
        ).fetchall()
        if not rows:
            return SupersessionAlertResult(detected=False)

        xray = [_row_to_xray_info(r) for r in rows]
        chosen = _select_best_supersession_row(rows, {c.doc_code for c in active_top_chunks})
        old_doc_id, old_doc_code, old_version = str(chosen["old_doc_id"]), str(chosen["old_doc_code"]), str(chosen["old_version"])
        old_eff = _format_effective_range(chosen["old_effective_from"], chosen.get("old_effective_to"))
        new_doc_id = _str_or_empty(chosen.get("new_doc_id"))
        new_doc_code = _str_or_empty(chosen.get("new_doc_code"))
        new_version = _str_or_empty(chosen.get("new_version"))
        new_eff_from = chosen.get("new_effective_from")
        new_eff = _format_effective_range(new_eff_from, chosen.get("new_effective_to")) if new_eff_from else ""
        new_excerpt, diff_lines = _resolve_new_clause_diff(
            conn,
            (old_doc_id, f"{old_doc_code} {old_version} ({old_eff})"),
            (new_doc_id, f"{new_doc_code} {new_version} ({new_eff})"),
            active_top_chunks,
        )

    return SupersessionAlertResult(
        detected=True, old_doc_id=old_doc_id, old_doc_code=old_doc_code, old_version=old_version,
        old_effective_range=old_eff, old_excerpt=str(chosen["old_excerpt"]).strip()[:500],
        new_doc_id=new_doc_id, new_doc_code=new_doc_code, new_version=new_version,
        new_effective_range=new_eff, new_excerpt=new_excerpt[:500],
        diff_lines=diff_lines, superseded_xray=xray,
    )


def compute_policy_diff(*, db: DatabaseManager, tenant_id: str, user_role: str, old_doc_id: str, new_doc_id: str) -> PolicyDiffResult:
    """Compute a clause-level diff strictly for two RLS-visible documents."""
    old_uuid, new_uuid = UUID(old_doc_id.strip()), UUID(new_doc_id.strip())
    with db.rls_transaction(tenant_id, user_role) as conn:
        old_doc = conn.execute("SELECT id, doc_code, version, title, effective_from, effective_to FROM documents WHERE id = %s", (old_uuid,)).fetchone()
        new_doc = conn.execute("SELECT id, doc_code, version, title, effective_from, effective_to FROM documents WHERE id = %s", (new_uuid,)).fetchone()
        if old_doc is None or new_doc is None:
            raise PermissionError(f"One or both documents ({old_doc_id}, {new_doc_id}) are not accessible for tenant '{tenant_id}' role '{user_role}'.")
        old_text, _ = _load_doc_text(conn, str(old_uuid))
        new_text, _ = _load_doc_text(conn, str(new_uuid))

    old_eff = _format_effective_range(old_doc["effective_from"], old_doc.get("effective_to"))
    new_eff = _format_effective_range(new_doc["effective_from"], new_doc.get("effective_to"))
    unified_lines = _build_unified_diff_lines(old_text, new_text, f"{old_doc['doc_code']} {old_doc['version']} ({old_eff})", f"{new_doc['doc_code']} {new_doc['version']} ({new_eff})")
    return PolicyDiffResult(
        old_doc_id=str(old_doc["id"]), old_doc_code=str(old_doc["doc_code"]), old_version=str(old_doc["version"]),
        old_title=str(old_doc["title"]), old_effective_range=old_eff,
        new_doc_id=str(new_doc["id"]), new_doc_code=str(new_doc["doc_code"]), new_version=str(new_doc["version"]),
        new_title=str(new_doc["title"]), new_effective_range=new_eff,
        diff_lines=_parse_structured_diff(unified_lines), unified_diff="\n".join(unified_lines),
    )
