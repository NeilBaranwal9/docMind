"""Layout-aware PDF parser using Docling with PyMuPDF normalized bbox fallback.

Guarantees:
- 100% of extracted elements carry valid top-left normalized bounding boxes.
- Tables are kept atomic as Markdown tables (content_type = "table").
- Running header/footer chrome lines are filtered out cleanly.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf as fitz

logger = logging.getLogger(__name__)

SECTION_HEADING_RE = re.compile(r"^\s*(§\s*\d+(?:\.\d+)*\b.*|\d+\.\d+\s+[A-Z].*)$")
CHROME_TOP_RATIO = 0.055
CHROME_BOTTOM_RATIO = 0.945


@dataclass(frozen=True)
class NormalizedBBox:
    """Top-left normalized PDF bounding box compatible with pdf.js overlays."""

    x0: float
    y0: float
    x1: float
    y1: float
    page_width: float
    page_height: float

    def to_dict(self) -> dict[str, float]:
        return {
            "x0": round(self.x0, 6),
            "y0": round(self.y0, 6),
            "x1": round(self.x1, 6),
            "y1": round(self.y1, 6),
            "page_width": round(self.page_width, 3),
            "page_height": round(self.page_height, 3),
        }

    def is_valid(self) -> bool:
        return (
            0.0 <= self.x0 < self.x1 <= 1.0
            and 0.0 <= self.y0 < self.y1 <= 1.0
            and self.page_width > 0.0
            and self.page_height > 0.0
        )


def normalize_bbox(x0: float, y0: float, x1: float, y1: float, page_width: float, page_height: float) -> NormalizedBBox:
    """Normalize top-left PDF coordinates to [0, 1] with non-degenerate width/height."""
    pw, ph = max(float(page_width), 1.0), max(float(page_height), 1.0)
    lx0, lx1 = min(x0, x1), max(x0, x1)
    ly0, ly1 = min(y0, y1), max(y0, y1)
    nx0 = max(0.0, min(0.995, lx0 / pw))
    ny0 = max(0.0, min(0.995, ly0 / ph))
    nx1 = max(nx0 + 0.005, min(1.0, lx1 / pw))
    ny1 = max(ny0 + 0.005, min(1.0, ly1 / ph))
    bbox = NormalizedBBox(max(0.0, nx1 - 0.005) if nx1 <= nx0 else nx0, max(0.0, ny1 - 0.005) if ny1 <= ny0 else ny0, nx1, ny1, pw, ph)
    if not bbox.is_valid():
        raise ValueError(f"Failed to normalize bounding box: {bbox}")
    return bbox


def union_bboxes(boxes: list[NormalizedBBox]) -> NormalizedBBox:
    """Return the minimal bounding box enclosing all provided boxes on a page."""
    if not boxes:
        raise ValueError("Cannot compute union of empty bounding box list.")
    first = boxes[0]
    return NormalizedBBox(
        x0=min(b.x0 for b in boxes),
        y0=min(b.y0 for b in boxes),
        x1=max(b.x1 for b in boxes),
        y1=max(b.y1 for b in boxes),
        page_width=first.page_width,
        page_height=first.page_height,
    )


@dataclass(frozen=True)
class ParsedElement:
    page_number: int
    section_header: str
    content: str
    content_type: str  # "paragraph" | "table" | "clause"
    bbox: NormalizedBBox
    order_index: int


@dataclass(frozen=True)
class ParsedDocument:
    page_count: int
    elements: list[ParsedElement]
    parser_backend: str  # "docling" | "docling+pymupdf" | "pymupdf"


def _rows_to_markdown(rows: list[list[str | None]]) -> str:
    cleaned_rows = [
        [" ".join((c or "").replace("\n", " ").split()).replace("|", "\\|") for c in raw_row]
        for raw_row in rows
    ]
    cleaned_rows = [r for r in cleaned_rows if any(r)]
    if not cleaned_rows:
        return ""
    cols = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (cols - len(r)) for r in cleaned_rows]
    lines = ["| " + " | ".join(padded[0]) + " |", "| " + " | ".join(["---"] * cols) + " |"]
    lines.extend("| " + " | ".join(r) + " |" for r in padded[1:])
    return "\n".join(lines)


def _clean_text(text: str) -> str:
    return "\n".join(line for line in (" ".join(raw.split()) for raw in text.splitlines()) if line).strip()


def _is_chrome_box(bbox: NormalizedBBox) -> bool:
    return bbox.y1 <= CHROME_TOP_RATIO or bbox.y0 >= CHROME_BOTTOM_RATIO


def _rect_overlap_ratio(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> float:
    ix0, iy0 = max(inner[0], outer[0]), max(inner[1], outer[1])
    ix1, iy1 = min(inner[2], outer[2]), min(inner[3], outer[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    area = max((inner[2] - inner[0]) * (inner[3] - inner[1]), 1e-6)
    return ((ix1 - ix0) * (iy1 - iy0)) / area


def _is_metadata_grid_table(md_text: str) -> bool:
    lowered = md_text.lower()
    return ("document id" in lowered and "effective from" in lowered) or ("policy owner" in lowered and "final approver" in lowered)


def _search_probe_bbox(page: Any, compact: str, pw: float, ph: float) -> NormalizedBBox | None:
    for probe in (compact[:120], compact[:60], " ".join(compact.split()[:8])):
        if len(probe) < 6:
            continue
        rects = page.search_for(probe)
        if rects:
            return normalize_bbox(min(r.x0 for r in rects), min(r.y0 for r in rects), max(r.x1 for r in rects), max(r.y1 for r in rects), pw, ph)
    return None


def _score_block_overlap(block: Any, q_tokens: set[str], pw: float, ph: float) -> tuple[float, tuple[float, float, float, float]] | None:
    bx0, by0, bx1, by1, btext, _bno, btype = block
    if btype != 0 or not isinstance(btext, str):
        return None
    rect = (float(bx0), float(by0), float(bx1), float(by1))
    if _is_chrome_box(normalize_bbox(*rect, pw, ph)):
        return None
    b_tokens = set(re.findall(r"[a-z0-9]{3,}", btext.lower()))
    score = (len(q_tokens & b_tokens) / len(q_tokens)) if b_tokens else 0.0
    return score, rect


def _token_overlap_bbox(page: Any, compact: str, pw: float, ph: float) -> NormalizedBBox | None:
    q_tokens = set(re.findall(r"[a-z0-9]{3,}", compact.lower()))
    if not q_tokens:
        return None
    scored = [res for blk in page.get_text("blocks") if (res := _score_block_overlap(blk, q_tokens, pw, ph)) is not None]
    if not scored:
        return None
    best_score, best_rect = max(scored, key=lambda pair: pair[0])
    return normalize_bbox(*best_rect, pw, ph) if best_score >= 0.25 else None


def _locate_text_bbox_pymupdf(page: Any, text: str) -> NormalizedBBox | None:
    compact = " ".join(text.split())
    if not compact:
        return None
    pw, ph = float(page.rect.width), float(page.rect.height)
    return _search_probe_bbox(page, compact, pw, ph) or _token_overlap_bbox(page, compact, pw, ph)


def _extract_table_bbox_pymupdf(page: Any, md_text: str) -> NormalizedBBox | None:
    pw, ph = float(page.rect.width), float(page.rect.height)
    finder = page.find_tables()
    if not finder or not finder.tables:
        return None
    md_tokens = set(re.findall(r"[a-z0-9]{3,}", md_text.lower()))
    best_score, best_box = -1.0, None
    for tbl in finder.tables:
        joined = " ".join(c or "" for row in tbl.extract() for c in row)
        overlap = len(md_tokens & set(re.findall(r"[a-z0-9]{3,}", joined.lower()))) / max(len(md_tokens), 1)
        if overlap > best_score:
            best_score = overlap
            tx0, ty0, tx1, ty1 = (float(v) for v in tbl.bbox)
            best_box = normalize_bbox(tx0, ty0, tx1, ty1, pw, ph)
    return best_box if best_score >= 0.2 else None


def _extract_pymupdf_tables(page: Any, pw: float, ph: float) -> tuple[list[tuple[float, float, str, str, NormalizedBBox]], list[tuple[float, float, float, float]]]:
    items: list[tuple[float, float, str, str, NormalizedBBox]] = []
    rects: list[tuple[float, float, float, float]] = []
    finder = page.find_tables()
    for tbl in (finder.tables if finder and finder.tables else []):
        rows = tbl.extract()
        md = _rows_to_markdown(rows) if rows and len(rows) >= 2 else ""
        tx0, ty0, tx1, ty1 = (float(v) for v in tbl.bbox)
        norm = normalize_bbox(tx0, ty0, tx1, ty1, pw, ph)
        if md and not _is_chrome_box(norm):
            rects.append((tx0, ty0, tx1, ty1))
            items.append((ty0, tx0, "table", md, norm))
    return items, rects


def _extract_pymupdf_text_blocks(page: Any, pw: float, ph: float, table_rects: list[tuple[float, float, float, float]]) -> list[tuple[float, float, str, str, NormalizedBBox]]:
    items: list[tuple[float, float, str, str, NormalizedBBox]] = []
    for bx0, by0, bx1, by1, btext, _bno, btype in page.get_text("blocks"):
        if btype != 0 or not isinstance(btext, str):
            continue
        rect = (float(bx0), float(by0), float(bx1), float(by1))
        norm = normalize_bbox(*rect, pw, ph)
        if _is_chrome_box(norm) or any(_rect_overlap_ratio(rect, tr) >= 0.5 for tr in table_rects):
            continue
        if (cleaned := _clean_text(btext)):
            items.append((float(by0), float(bx0), "text", cleaned, norm))
    return items


def _collect_pymupdf_page_items(page: Any) -> list[tuple[float, float, str, str, NormalizedBBox]]:
    pw, ph = float(page.rect.width), float(page.rect.height)
    table_items, table_rects = _extract_pymupdf_tables(page, pw, ph)
    text_items = _extract_pymupdf_text_blocks(page, pw, ph, table_rects)
    items = table_items + text_items
    items.sort(key=lambda it: (round(it[0], 1), round(it[1], 1)))
    return items


def _next_table_caption_section(text: str, current_section: str) -> str:
    if text.startswith("Table ") and "—" in text and len(text) <= 160:
        return text.split("—")[0].strip()
    return current_section


def _classify_element(
    *,
    is_table: bool,
    is_header: bool,
    text: str,
    current_section: str,
    page_num: int,
    bbox: NormalizedBBox,
    order_idx: int,
) -> tuple[ParsedElement, str]:
    if is_table:
        label = "Document Metadata" if _is_metadata_grid_table(text) else current_section
        return ParsedElement(page_num, label, text, "table", bbox, order_idx), current_section
    if is_header or (SECTION_HEADING_RE.match(text) and len(text) <= 140):
        return ParsedElement(page_num, text, text, "clause", bbox, order_idx), text
    next_section = _next_table_caption_section(text, current_section)
    ctype = "clause" if ("§" in text and len(text) < 420) else "paragraph"
    return ParsedElement(page_num, next_section, text, ctype, bbox, order_idx), next_section


def parse_with_pymupdf(pdf_path: Path) -> ParsedDocument:
    """Extract layout-aware paragraphs, section headers, and atomic Markdown tables via PyMuPDF."""
    doc: Any = fitz.open(str(pdf_path))  # type: ignore[no-untyped-call]
    try:
        elements: list[ParsedElement] = []
        current_section = "Document Overview"
        for page_idx in range(len(doc)):
            for _y0, _x0, kind, content, bbox in _collect_pymupdf_page_items(doc[page_idx]):
                elem, current_section = _classify_element(
                    is_table=(kind == "table"), is_header=False, text=content,
                    current_section=current_section, page_num=page_idx + 1, bbox=bbox, order_idx=len(elements),
                )
                elements.append(elem)
        if not elements:
            raise RuntimeError(f"PyMuPDF extracted zero elements from {pdf_path}.")
        return ParsedDocument(page_count=len(doc), elements=elements, parser_backend="pymupdf")
    finally:
        doc.close()


def _resolve_docling_item_bbox(item: Any, fitz_doc: Any, page_count: int, text: str, is_table: bool) -> tuple[int, NormalizedBBox, bool]:
    prov_list = getattr(item, "prov", None) or []
    page_num = 1
    if prov_list:
        prov = prov_list[0]
        page_num = max(1, min(page_count, int(getattr(prov, "page_no", 1))))
        fitz_page = fitz_doc[page_num - 1]
        pw, ph = float(fitz_page.rect.width), float(fitz_page.rect.height)
        raw_bbox = getattr(prov, "bbox", None)
        if raw_bbox is not None:
            tl = raw_bbox.to_top_left_origin(ph)
            return page_num, normalize_bbox(float(tl.l), float(tl.t), float(tl.r), float(tl.b), pw, ph), False
    fitz_page = fitz_doc[page_num - 1]
    pw, ph = float(fitz_page.rect.width), float(fitz_page.rect.height)
    fallback = _extract_table_bbox_pymupdf(fitz_page, text) if is_table else _locate_text_bbox_pymupdf(fitz_page, text)
    return page_num, fallback or normalize_bbox(0.0, 0.08 * ph, pw, 0.92 * ph, pw, ph), True


def _extract_docling_elements(docling_doc: Any, fitz_doc: Any, table_cls: Any, text_cls: Any, header_cls: Any) -> tuple[list[ParsedElement], bool]:
    page_count, used_fallback = len(fitz_doc), False
    elements: list[ParsedElement] = []
    current_section = "Document Overview"
    for item, _level in docling_doc.iterate_items():
        if not isinstance(item, (table_cls, text_cls, header_cls)):
            continue
        is_table = isinstance(item, table_cls)
        text = item.export_to_markdown(doc=docling_doc).strip() if is_table else _clean_text(getattr(item, "text", ""))
        if not text:
            continue
        page_num, norm_box, fell_back = _resolve_docling_item_bbox(item, fitz_doc, page_count, text, is_table)
        used_fallback = used_fallback or fell_back
        if _is_chrome_box(norm_box):
            continue
        elem, current_section = _classify_element(
            is_table=is_table, is_header=isinstance(item, header_cls), text=text,
            current_section=current_section, page_num=page_num, bbox=norm_box, order_idx=len(elements),
        )
        elements.append(elem)
    return elements, used_fallback


class LayoutPdfParser:
    """Docling-first layout parser with automatic PyMuPDF bbox fallback."""

    def __init__(self, *, use_docling: bool = True) -> None:
        self._use_docling = use_docling
        self._converter: Any | None = None
        self._docling_unavailable = False

    def _get_docling_converter(self) -> Any:
        if self._converter is not None:
            return self._converter
        from docling.datamodel.base_models import InputFormat
        from docling.datamodel.pipeline_options import PdfPipelineOptions
        from docling.document_converter import DocumentConverter, PdfFormatOption

        opts = PdfPipelineOptions()
        opts.do_ocr = False
        opts.do_table_structure = True
        self._converter = DocumentConverter(format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=opts)})
        return self._converter

    def parse(self, pdf_path: Path) -> ParsedDocument:
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")
        if self._use_docling and not self._docling_unavailable:
            try:
                return self._parse_with_docling(pdf_path)
            except Exception as exc:
                logger.warning("Docling parse failed for %s (%s); falling back to PyMuPDF layout parser.", pdf_path.name, exc)
                if isinstance(exc, ImportError):
                    self._docling_unavailable = True
        return parse_with_pymupdf(pdf_path)

    def _parse_with_docling(self, pdf_path: Path) -> ParsedDocument:
        from docling_core.types.doc.document import (  # type: ignore[attr-defined]
            SectionHeaderItem,
            TableItem,
            TextItem,
        )

        docling_doc = self._get_docling_converter().convert(str(pdf_path)).document
        fitz_doc: Any = fitz.open(str(pdf_path))  # type: ignore[no-untyped-call]
        try:
            elements, used_fallback = _extract_docling_elements(docling_doc, fitz_doc, TableItem, TextItem, SectionHeaderItem)
            if not elements:
                return parse_with_pymupdf(pdf_path)
            return ParsedDocument(page_count=len(fitz_doc), elements=elements, parser_backend="docling+pymupdf" if used_fallback else "docling")
        finally:
            fitz_doc.close()
