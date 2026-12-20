"""Layout-aware PDF parser using Docling with PyMuPDF normalized bbox fallback.

Guarantees:
- 100% of extracted elements carry valid top-left normalized bounding boxes
  {"x0", "y0", "x1", "y1", "page_width", "page_height"} where 0 <= x0 < x1 <= 1
  and 0 <= y0 < y1 <= 1.
- Tables are kept atomic as Markdown tables (content_type = "table").
- Running header/footer chrome lines are filtered out so repeated margins do not
  corrupt embeddings or section boundaries.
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


def normalize_bbox(
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    page_width: float,
    page_height: float,
) -> NormalizedBBox:
    """Normalize top-left PDF coordinates to [0, 1] with non-degenerate width/height."""
    pw = max(float(page_width), 1.0)
    ph = max(float(page_height), 1.0)

    lx0 = min(x0, x1)
    lx1 = max(x0, x1)
    ly0 = min(y0, y1)
    ly1 = max(y0, y1)

    nx0 = max(0.0, min(0.995, lx0 / pw))
    ny0 = max(0.0, min(0.995, ly0 / ph))
    nx1 = max(nx0 + 0.005, min(1.0, lx1 / pw))
    ny1 = max(ny0 + 0.005, min(1.0, ly1 / ph))

    if nx1 <= nx0:
        nx0 = max(0.0, nx1 - 0.005)
    if ny1 <= ny0:
        ny0 = max(0.0, ny1 - 0.005)

    bbox = NormalizedBBox(nx0, ny0, nx1, ny1, pw, ph)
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
    """Single layout element extracted from a PDF page."""

    page_number: int
    section_header: str
    content: str
    content_type: str  # "paragraph" | "table" | "clause"
    bbox: NormalizedBBox
    order_index: int


@dataclass(frozen=True)
class ParsedDocument:
    """Structured parse output for an entire PDF file."""

    page_count: int
    elements: list[ParsedElement]
    parser_backend: str  # "docling" | "docling+pymupdf" | "pymupdf"


def _rows_to_markdown(rows: list[list[str | None]]) -> str:
    """Convert extracted table rows into a clean, atomic Markdown table."""
    cleaned_rows: list[list[str]] = []
    for raw_row in rows:
        cells = [" ".join((c or "").replace("\n", " ").split()).replace("|", "\\|") for c in raw_row]
        if any(cells):
            cleaned_rows.append(cells)
    if not cleaned_rows:
        return ""

    col_count = max(len(r) for r in cleaned_rows)
    padded = [r + [""] * (col_count - len(r)) for r in cleaned_rows]
    header = "| " + " | ".join(padded[0]) + " |"
    separator = "| " + " | ".join(["---"] * col_count) + " |"
    body = ["| " + " | ".join(r) + " |" for r in padded[1:]]
    return "\n".join([header, separator, *body])


def _clean_text(text: str) -> str:
    """Normalize internal whitespace while preserving meaningful line breaks."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    return "\n".join(line for line in lines if line).strip()


def _is_chrome_box(bbox: NormalizedBBox) -> bool:
    """Return True for repeated running headers/footers in the top/bottom page margins."""
    return bbox.y1 <= CHROME_TOP_RATIO or bbox.y0 >= CHROME_BOTTOM_RATIO


def _rect_overlap_ratio(inner: tuple[float, float, float, float], outer: tuple[float, float, float, float]) -> float:
    ix0 = max(inner[0], outer[0])
    iy0 = max(inner[1], outer[1])
    ix1 = min(inner[2], outer[2])
    iy1 = min(inner[3], outer[3])
    if ix1 <= ix0 or iy1 <= iy0:
        return 0.0
    inter_area = (ix1 - ix0) * (iy1 - iy0)
    inner_area = max((inner[2] - inner[0]) * (inner[3] - inner[1]), 1e-6)
    return inter_area / inner_area


def _is_metadata_grid_table(md_text: str) -> bool:
    """Detect DocMind cover metadata key-value tables so they are kept informative, not skipped."""
    lowered = md_text.lower()
    return ("document id" in lowered and "effective from" in lowered) or ("policy owner" in lowered and "final approver" in lowered)


def _locate_text_bbox_pymupdf(page: Any, text: str) -> NormalizedBBox | None:
    """Find a top-left normalized bbox on a PyMuPDF page matching element text."""
    pw = float(page.rect.width)
    ph = float(page.rect.height)
    compact = " ".join(text.split())
    if not compact:
        return None

    probe_candidates = [compact[:120], compact[:60], " ".join(compact.split()[:8])]
    for probe in probe_candidates:
        if len(probe) < 6:
            continue
        rects = page.search_for(probe)
        if rects:
            # Expand to matching text blocks to cover the full paragraph/table excerpt
            ux0 = min(r.x0 for r in rects)
            uy0 = min(r.y0 for r in rects)
            ux1 = max(r.x1 for r in rects)
            uy1 = max(r.y1 for r in rects)
            return normalize_bbox(ux0, uy0, ux1, uy1, pw, ph)

    # Fall back to token-overlap matching against page text blocks
    query_tokens = {tok for tok in re.findall(r"[a-z0-9]{3,}", compact.lower())}
    if not query_tokens:
        return None

    best_score = 0.0
    best_rect: tuple[float, float, float, float] | None = None
    for block in page.get_text("blocks"):
        bx0, by0, bx1, by1, btext, _bno, btype = block
        if btype != 0 or not isinstance(btext, str):
            continue
        norm = normalize_bbox(float(bx0), float(by0), float(bx1), float(by1), pw, ph)
        if _is_chrome_box(norm):
            continue
        btokens = set(re.findall(r"[a-z0-9]{3,}", btext.lower()))
        if not btokens:
            continue
        score = len(query_tokens & btokens) / len(query_tokens)
        if score > best_score:
            best_score = score
            best_rect = (float(bx0), float(by0), float(bx1), float(by1))
    if best_rect is not None and best_score >= 0.25:
        return normalize_bbox(*best_rect, pw, ph)
    return None


def _extract_table_bbox_pymupdf(page: Any, md_text: str) -> NormalizedBBox | None:
    """Match a Markdown table back to a PyMuPDF detected table bounding box."""
    pw = float(page.rect.width)
    ph = float(page.rect.height)
    finder = page.find_tables()
    if not finder or not finder.tables:
        return None
    md_tokens = set(re.findall(r"[a-z0-9]{3,}", md_text.lower()))
    best_score = -1.0
    best_box: NormalizedBBox | None = None
    for tbl in finder.tables:
        extracted = tbl.extract()
        joined = " ".join(c or "" for row in extracted for c in row)
        t_tokens = set(re.findall(r"[a-z0-9]{3,}", joined.lower()))
        overlap = len(md_tokens & t_tokens) / max(len(md_tokens), 1)
        if overlap > best_score:
            best_score = overlap
            x0, y0, x1, y1 = tbl.bbox
            best_box = normalize_bbox(float(x0), float(y0), float(x1), float(y1), pw, ph)
    return best_box if best_score >= 0.2 else None


def parse_with_pymupdf(pdf_path: Path) -> ParsedDocument:
    """Extract layout-aware paragraphs, section headers, and atomic Markdown tables via PyMuPDF."""
    doc: Any = fitz.open(str(pdf_path))  # type: ignore[no-untyped-call]
    try:
        page_count = len(doc)
        elements: list[ParsedElement] = []
        current_section = "Document Overview"
        order_idx = 0

        for page_idx in range(page_count):
            page = doc[page_idx]
            page_num = page_idx + 1
            pw = float(page.rect.width)
            ph = float(page.rect.height)

            page_items: list[tuple[float, float, str, str, NormalizedBBox]] = []
            table_rects: list[tuple[float, float, float, float]] = []

            # 1. Detect atomic tables first so their interior cells are not duplicated as paragraphs
            finder = page.find_tables()
            if finder and finder.tables:
                for tbl in finder.tables:
                    rows = tbl.extract()
                    if not rows or len(rows) < 2:
                        continue
                    md_table = _rows_to_markdown(rows)
                    if not md_table:
                        continue
                    tx0, ty0, tx1, ty1 = (float(v) for v in tbl.bbox)
                    norm_box = normalize_bbox(tx0, ty0, tx1, ty1, pw, ph)
                    if _is_chrome_box(norm_box):
                        continue
                    table_rects.append((tx0, ty0, tx1, ty1))
                    page_items.append((ty0, tx0, "table", md_table, norm_box))

            # 2. Extract non-table text blocks in reading order
            for block in page.get_text("blocks"):
                bx0, by0, bx1, by1, btext, _bno, btype = block
                if btype != 0 or not isinstance(btext, str):
                    continue
                rect = (float(bx0), float(by0), float(bx1), float(by1))
                norm_box = normalize_bbox(*rect, pw, ph)
                if _is_chrome_box(norm_box):
                    continue
                if any(_rect_overlap_ratio(rect, trect) >= 0.5 for trect in table_rects):
                    continue
                cleaned = _clean_text(btext)
                if not cleaned:
                    continue
                page_items.append((float(by0), float(bx0), "text", cleaned, norm_box))

            # Sort top-to-bottom, left-to-right
            page_items.sort(key=lambda item: (round(item[0], 1), round(item[1], 1)))

            for _y0, _x0, kind, content, bbox in page_items:
                if kind == "table":
                    label = current_section
                    if _is_metadata_grid_table(content):
                        label = "Document Metadata"
                    elements.append(
                        ParsedElement(
                            page_number=page_num,
                            section_header=label,
                            content=content,
                            content_type="table",
                            bbox=bbox,
                            order_index=order_idx,
                        )
                    )
                    order_idx += 1
                    continue

                if SECTION_HEADING_RE.match(content) and len(content) <= 140:
                    current_section = content
                    elements.append(
                        ParsedElement(
                            page_number=page_num,
                            section_header=current_section,
                            content=content,
                            content_type="clause",
                            bbox=bbox,
                            order_index=order_idx,
                        )
                    )
                    order_idx += 1
                    continue

                if content.startswith("Table ") and len(content) <= 160:
                    current_section = content.split("—")[0].strip() if "—" in content else current_section
                ctype = "clause" if ("§" in content and len(content) < 420) else "paragraph"
                elements.append(
                    ParsedElement(
                        page_number=page_num,
                        section_header=current_section,
                        content=content,
                        content_type=ctype,
                        bbox=bbox,
                        order_index=order_idx,
                    )
                )
                order_idx += 1

        if not elements:
            raise RuntimeError(f"PyMuPDF extracted zero elements from {pdf_path}.")
        return ParsedDocument(page_count=page_count, elements=elements, parser_backend="pymupdf")
    finally:
        doc.close()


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

        pipeline_opts = PdfPipelineOptions()
        pipeline_opts.do_ocr = False
        pipeline_opts.do_table_structure = True
        self._converter = DocumentConverter(
            format_options={
                InputFormat.PDF: PdfFormatOption(pipeline_options=pipeline_opts),
            }
        )
        return self._converter

    def parse(self, pdf_path: Path) -> ParsedDocument:
        """Parse a PDF into ordered layout elements with guaranteed normalized bboxes."""
        if not pdf_path.exists():
            raise FileNotFoundError(f"PDF file not found: {pdf_path}")

        if self._use_docling and not self._docling_unavailable:
            try:
                return self._parse_with_docling(pdf_path)
            except Exception as exc:
                logger.warning(
                    "Docling parse failed for %s (%s); falling back to PyMuPDF layout parser.",
                    pdf_path.name,
                    exc,
                )
                if isinstance(exc, ImportError):
                    self._docling_unavailable = True

        return parse_with_pymupdf(pdf_path)

    def _parse_with_docling(self, pdf_path: Path) -> ParsedDocument:
        from docling_core.types.doc.document import (  # type: ignore[attr-defined]
            SectionHeaderItem,
            TableItem,
            TextItem,
        )

        converter = self._get_docling_converter()
        result = converter.convert(str(pdf_path))
        docling_doc = result.document

        fitz_doc: Any = fitz.open(str(pdf_path))  # type: ignore[no-untyped-call]
        try:
            page_count = len(fitz_doc)
            used_fallback = False
            elements: list[ParsedElement] = []
            current_section = "Document Overview"
            order_idx = 0

            for item, _level in docling_doc.iterate_items():
                if isinstance(item, TableItem):
                    is_table = True
                    text = item.export_to_markdown(doc=docling_doc).strip()
                elif isinstance(item, (TextItem, SectionHeaderItem)):
                    is_table = False
                    text = _clean_text(getattr(item, "text", ""))
                else:
                    continue
                if not text:
                    continue

                page_num = 1
                norm_box: NormalizedBBox | None = None
                prov_list = getattr(item, "prov", None) or []
                if prov_list:
                    prov = prov_list[0]
                    page_num = max(1, min(page_count, int(getattr(prov, "page_no", 1))))
                    fitz_page = fitz_doc[page_num - 1]
                    page_w = float(fitz_page.rect.width)
                    page_h = float(fitz_page.rect.height)
                    raw_bbox = getattr(prov, "bbox", None)
                    if raw_bbox is not None:
                        tl = raw_bbox.to_top_left_origin(page_h)
                        norm_box = normalize_bbox(float(tl.l), float(tl.t), float(tl.r), float(tl.b), page_w, page_h)

                if norm_box is None:
                    used_fallback = True
                    fitz_page = fitz_doc[page_num - 1]
                    norm_box = (
                        _extract_table_bbox_pymupdf(fitz_page, text)
                        if is_table
                        else _locate_text_bbox_pymupdf(fitz_page, text)
                    )
                    if norm_box is None:
                        norm_box = normalize_bbox(
                            0.0,
                            0.08 * float(fitz_page.rect.height),
                            float(fitz_page.rect.width),
                            0.92 * float(fitz_page.rect.height),
                            float(fitz_page.rect.width),
                            float(fitz_page.rect.height),
                        )

                if _is_chrome_box(norm_box):
                    continue

                if isinstance(item, SectionHeaderItem) or (
                    not is_table and SECTION_HEADING_RE.match(text) and len(text) <= 140
                ):
                    current_section = text
                    elements.append(
                        ParsedElement(
                            page_number=page_num,
                            section_header=current_section,
                            content=text,
                            content_type="clause",
                            bbox=norm_box,
                            order_index=order_idx,
                        )
                    )
                    order_idx += 1
                    continue

                if is_table:
                    label = "Document Metadata" if _is_metadata_grid_table(text) else current_section
                    elements.append(
                        ParsedElement(
                            page_number=page_num,
                            section_header=label,
                            content=text,
                            content_type="table",
                            bbox=norm_box,
                            order_index=order_idx,
                        )
                    )
                    order_idx += 1
                    continue

                ctype = "clause" if ("§" in text and len(text) < 420) else "paragraph"
                elements.append(
                    ParsedElement(
                        page_number=page_num,
                        section_header=current_section,
                        content=text,
                        content_type=ctype,
                        bbox=norm_box,
                        order_index=order_idx,
                    )
                )
                order_idx += 1

            if not elements:
                return parse_with_pymupdf(pdf_path)

            backend = "docling+pymupdf" if used_fallback else "docling"
            return ParsedDocument(page_count=page_count, elements=elements, parser_backend=backend)
        finally:
            fitz_doc.close()
