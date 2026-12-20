"""Section-aware and table-atomic chunker with normalized bbox union tracking."""

from __future__ import annotations

from dataclasses import dataclass

from docmind_worker.ingestion.parser import (
    NormalizedBBox,
    ParsedDocument,
    ParsedElement,
    union_bboxes,
)

TARGET_MAX_TOKENS = 420
OVERLAP_TOKENS = 50
WORDS_TO_TOKENS = 1.33


@dataclass(frozen=True)
class DocumentChunk:
    """Single indexable chunk with clean display text, contextual embed text, and valid bbox."""

    chunk_index: int
    section_header: str
    content: str
    content_type: str  # "paragraph" | "table" | "clause"
    page_number: int
    bbox: NormalizedBBox
    embed_text: str


def estimate_tokens(text: str) -> int:
    """Fast deterministic token estimator (~1.33 tokens per whitespace word)."""
    words = text.split()
    return max(1, round(len(words) * WORDS_TO_TOKENS)) if words else 0


def _build_embed_text(
    *,
    title: str,
    doc_code: str,
    version: str,
    section_header: str,
    effective_from: str,
    effective_to: str | None,
    body: str,
) -> str:
    eff_end = effective_to or "Present"
    header = (
        f"[Document: {title} ({doc_code} {version}) | "
        f"Section: {section_header} | "
        f"Effective: {effective_from} to {eff_end}]"
    )
    return f"{header}\n{body}"


def _split_long_section(
    elements: list[ParsedElement],
    *,
    max_tokens: int,
    overlap_tokens: int,
) -> list[tuple[str, NormalizedBBox]]:
    """Split an oversized text section into overlapping windows with tight bbox unions."""
    max_words = max(80, int(max_tokens / WORDS_TO_TOKENS))
    overlap_words = max(10, int(overlap_tokens / WORDS_TO_TOKENS))

    # Build word stream mapped back to source element bbox
    word_boxes: list[tuple[str, NormalizedBBox]] = []
    for elem in elements:
        for word in elem.content.split():
            word_boxes.append((word, elem.bbox))

    if not word_boxes:
        return []
    if len(word_boxes) <= max_words:
        joined = "\n\n".join(e.content for e in elements)
        return [(joined, union_bboxes([e.bbox for e in elements]))]

    windows: list[tuple[str, NormalizedBBox]] = []
    start = 0
    step = max(1, max_words - overlap_words)
    while start < len(word_boxes):
        end = min(len(word_boxes), start + max_words)
        slice_pairs = word_boxes[start:end]
        text = " ".join(w for w, _ in slice_pairs)
        bbox = union_bboxes([b for _, b in slice_pairs])
        windows.append((text, bbox))
        if end >= len(word_boxes):
            break
        start += step
    return windows


def chunk_document(
    parsed: ParsedDocument,
    *,
    doc_code: str,
    version: str,
    title: str,
    effective_from: str,
    effective_to: str | None,
    max_tokens: int = TARGET_MAX_TOKENS,
    overlap_tokens: int = OVERLAP_TOKENS,
) -> list[DocumentChunk]:
    """Chunk a parsed document preserving table atomicity and per-page section bboxes."""
    chunks: list[DocumentChunk] = []
    buffer: list[ParsedElement] = []
    buffer_key: tuple[int, str] | None = None

    def flush_buffer() -> None:
        nonlocal buffer, buffer_key
        if not buffer:
            return
        page_num, sec_header = buffer[0].page_number, buffer[0].section_header
        windows = _split_long_section(buffer, max_tokens=max_tokens, overlap_tokens=overlap_tokens)
        has_clause = any(e.content_type == "clause" for e in buffer)
        ctype = "clause" if has_clause and len(buffer) == 1 else "paragraph"
        for text, bbox in windows:
            if not text.strip():
                continue
            if not bbox.is_valid():
                raise ValueError(f"Invalid bbox emitted for {doc_code} {version} p.{page_num}: {bbox}")
            chunks.append(
                DocumentChunk(
                    chunk_index=len(chunks),
                    section_header=sec_header,
                    content=text.strip(),
                    content_type=ctype,
                    page_number=page_num,
                    bbox=bbox,
                    embed_text=_build_embed_text(
                        title=title,
                        doc_code=doc_code,
                        version=version,
                        section_header=sec_header,
                        effective_from=effective_from,
                        effective_to=effective_to,
                        body=text.strip(),
                    ),
                )
            )
        buffer = []
        buffer_key = None

    for elem in parsed.elements:
        if elem.content_type == "table":
            flush_buffer()
            if not elem.bbox.is_valid():
                raise ValueError(f"Invalid table bbox for {doc_code} {version} p.{elem.page_number}")
            chunks.append(
                DocumentChunk(
                    chunk_index=len(chunks),
                    section_header=elem.section_header,
                    content=elem.content.strip(),
                    content_type="table",
                    page_number=elem.page_number,
                    bbox=elem.bbox,
                    embed_text=_build_embed_text(
                        title=title,
                        doc_code=doc_code,
                        version=version,
                        section_header=elem.section_header,
                        effective_from=effective_from,
                        effective_to=effective_to,
                        body=elem.content.strip(),
                    ),
                )
            )
            continue

        key = (elem.page_number, elem.section_header)
        if buffer_key is not None and key != buffer_key:
            flush_buffer()
        buffer.append(elem)
        buffer_key = key

    flush_buffer()

    if not chunks:
        raise RuntimeError(f"Chunker produced zero chunks for {doc_code} {version}.")
    return chunks
