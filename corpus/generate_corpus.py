#!/usr/bin/env python3
"""Deterministic generator for Meridian Cloud Systems' 14-PDF compliance corpus.

Generates 14 multi-page PDF documents under corpus/pdfs/ with structured sections,
dense multi-column tables, running headers/footers, classification stamps,
effective date metadata, and supersession chains, plus corpus/manifest.json
(mirrored to corpus/pdfs/manifest.json for containerized ingestion).
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from html import escape as html_escape
from pathlib import Path
from typing import Any

from pypdf import PdfReader
from reportlab.lib import colors
from reportlab.lib.pagesizes import LETTER
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfgen import canvas
from reportlab.platypus import (
    HRFlowable,
    KeepTogether,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
CORPUS_DIR = REPO_ROOT / "corpus"
PDF_OUTPUT_DIR = CORPUS_DIR / "pdfs"

COMPANY_NAME = "Meridian Cloud Systems, Inc."
TENANT_ID = "meridian"

# Color palette for clean legal/corporate PDF documents
INK_PRIMARY = colors.HexColor("#0F172A")
INK_SECONDARY = colors.HexColor("#334155")
INK_MUTED = colors.HexColor("#64748B")
RULE_LIGHT = colors.HexColor("#CBD5E1")
RULE_STRONG = colors.HexColor("#1E293B")
BG_SUBTLE = colors.HexColor("#F8FAFC")
BG_ALT_ROW = colors.HexColor("#F1F5F9")
BG_HEADER = colors.HexColor("#0F172A")
ACCENT_BLUE = colors.HexColor("#0369A1")
ACCENT_AMBER = colors.HexColor("#92400E")
BG_AMBER = colors.HexColor("#FFFBEB")
BORDER_AMBER = colors.HexColor("#D97706")
ACCENT_RED = colors.HexColor("#991B1B")
BG_RED = colors.HexColor("#FEF2F2")
BORDER_RED = colors.HexColor("#DC2626")


@dataclass(frozen=True)
class TableSpec:
    caption: str
    headers: list[str]
    rows: list[list[str]]
    col_widths: list[float] | None = None


@dataclass(frozen=True)
class SectionSpec:
    number: str
    title: str
    paragraphs: list[str]
    bullets: list[str] = field(default_factory=list)
    table: TableSpec | None = None
    callout: tuple[str, str, str] | None = None  # (kind: info|amendment|restricted, title, body)
    page_break_before: bool = False


@dataclass(frozen=True)
class DocSpec:
    filename: str
    doc_code: str
    version: str
    title: str
    subtitle: str
    category: str
    classification: str
    access_roles: list[str]
    effective_from: str
    effective_to: str | None
    supersedes: str | None  # filename stem or doc_code-version identifier
    owner: str
    approver: str
    review_cycle: str
    summary: str
    sections: list[SectionSpec]


class MeridianCanvas(canvas.Canvas):
    """Two-pass canvas emitting running headers, classification stamps, and Page X of Y."""

    def __init__(self, *args: Any, doc_meta: DocSpec, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._doc_meta = doc_meta

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        total_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(total_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, total_pages: int) -> None:
        page_width, page_height = LETTER
        margin = 0.65 * inch
        page_num = self._pageNumber

        self.saveState()

        # Header bar
        top_y = page_height - 0.42 * inch
        self.setFont("Helvetica-Bold", 7.5)
        self.setFillColor(INK_PRIMARY)
        self.drawString(margin, top_y, COMPANY_NAME.upper())

        header_mid = f"{self._doc_meta.doc_code}  |  {self._doc_meta.version.upper()}"
        self.setFont("Helvetica", 7.5)
        self.setFillColor(INK_MUTED)
        self.drawCentredString(page_width / 2.0, top_y, header_mid)

        stamp_color = ACCENT_RED if "RESTRICTED" in self._doc_meta.classification else (
            ACCENT_AMBER if "AMENDMENT" in self._doc_meta.classification else ACCENT_BLUE
        )
        self.setFont("Helvetica-Bold", 7.0)
        self.setFillColor(stamp_color)
        self.drawRightString(page_width - margin, top_y, self._doc_meta.classification)

        self.setStrokeColor(RULE_LIGHT)
        self.setLineWidth(0.6)
        self.line(margin, top_y - 6, page_width - margin, top_y - 6)

        # Subtle watermark on restricted documents
        if "RESTRICTED" in self._doc_meta.classification:
            self.saveState()
            self.setFont("Helvetica-Bold", 38)
            self.setFillColor(colors.Color(0.6, 0.1, 0.1, alpha=0.055))
            self.translate(page_width / 2.0, page_height / 2.0)
            self.rotate(35)
            self.drawCentredString(0, 0, "CONFIDENTIAL - RESTRICTED")
            self.restoreState()

        # Footer bar
        foot_y = 0.42 * inch
        self.setStrokeColor(RULE_LIGHT)
        self.setLineWidth(0.6)
        self.line(margin, foot_y + 11, page_width - margin, foot_y + 11)

        eff_end = self._doc_meta.effective_to or "Present (Active)"
        roles_str = ", ".join(self._doc_meta.access_roles)
        self.setFont("Helvetica", 7.0)
        self.setFillColor(INK_MUTED)
        self.drawString(
            margin,
            foot_y,
            f"Effective: {self._doc_meta.effective_from} to {eff_end}   |   Scope: [{roles_str}]",
        )
        self.setFont("Helvetica-Bold", 7.0)
        self.setFillColor(INK_SECONDARY)
        self.drawRightString(page_width - margin, foot_y, f"Page {page_num} of {total_pages}")

        self.restoreState()


def build_styles() -> dict[str, ParagraphStyle]:
    base = getSampleStyleSheet()
    return {
        "eyebrow": ParagraphStyle(
            "Eyebrow",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.0,
            leading=10,
            textColor=ACCENT_BLUE,
            spaceAfter=4,
        ),
        "title": ParagraphStyle(
            "DocTitle",
            parent=base["Title"],
            fontName="Times-Bold",
            fontSize=19.5,
            leading=23,
            textColor=INK_PRIMARY,
            alignment=0,
            spaceAfter=4,
        ),
        "subtitle": ParagraphStyle(
            "DocSubtitle",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=10.0,
            leading=13.5,
            textColor=INK_SECONDARY,
            spaceAfter=10,
        ),
        "h2": ParagraphStyle(
            "SectionHeading",
            parent=base["Heading2"],
            fontName="Helvetica-Bold",
            fontSize=11.0,
            leading=14,
            textColor=INK_PRIMARY,
            spaceBefore=12,
            spaceAfter=4,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "BodyTextMeridian",
            parent=base["Normal"],
            fontName="Times-Roman",
            fontSize=9.6,
            leading=13.4,
            textColor=INK_PRIMARY,
            spaceAfter=6,
            alignment=0,
        ),
        "bullet": ParagraphStyle(
            "BulletMeridian",
            parent=base["Normal"],
            fontName="Times-Roman",
            fontSize=9.4,
            leading=12.8,
            textColor=INK_PRIMARY,
            leftIndent=14,
            bulletIndent=5,
            spaceAfter=3.5,
        ),
        "table_caption": ParagraphStyle(
            "TableCaption",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.4,
            leading=11,
            textColor=INK_SECONDARY,
            spaceBefore=6,
            spaceAfter=3,
            keepWithNext=True,
        ),
        "th": ParagraphStyle(
            "TableHeader",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.8,
            leading=10,
            textColor=colors.white,
        ),
        "td": ParagraphStyle(
            "TableCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=7.9,
            leading=10.6,
            textColor=INK_PRIMARY,
        ),
        "meta_label": ParagraphStyle(
            "MetaLabel",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=7.2,
            leading=9.2,
            textColor=INK_MUTED,
        ),
        "meta_value": ParagraphStyle(
            "MetaValue",
            parent=base["Normal"],
            fontName="Courier-Bold",
            fontSize=7.8,
            leading=10.2,
            textColor=INK_PRIMARY,
        ),
        "callout_title": ParagraphStyle(
            "CalloutTitle",
            parent=base["Normal"],
            fontName="Helvetica-Bold",
            fontSize=8.6,
            leading=11,
            textColor=INK_PRIMARY,
            spaceAfter=2,
        ),
        "callout_body": ParagraphStyle(
            "CalloutBody",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.4,
            leading=11.6,
            textColor=INK_SECONDARY,
        ),
        "summary_box": ParagraphStyle(
            "SummaryBox",
            parent=base["Normal"],
            fontName="Times-Italic",
            fontSize=9.4,
            leading=13.0,
            textColor=INK_SECONDARY,
        ),
        "sig_cell": ParagraphStyle(
            "SigCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8.0,
            leading=11,
            textColor=INK_SECONDARY,
        ),
    }


def make_callout(
    kind: str,
    title: str,
    body: str,
    styles: dict[str, ParagraphStyle],
    avail_width: float,
) -> Table:
    if kind == "restricted":
        bg, border, title_color = BG_RED, BORDER_RED, ACCENT_RED
    elif kind == "amendment":
        bg, border, title_color = BG_AMBER, BORDER_AMBER, ACCENT_AMBER
    else:
        bg, border, title_color = BG_SUBTLE, ACCENT_BLUE, ACCENT_BLUE

    t_style = ParagraphStyle("CTDynamic", parent=styles["callout_title"], textColor=title_color)
    content = [[Paragraph(html_escape(title, quote=False), t_style)], [Paragraph(html_escape(body, quote=False), styles["callout_body"])]]
    tbl = Table(content, colWidths=[avail_width])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), bg),
                ("LINEBEFORE", (0, 0), (0, -1), 3.0, border),
                ("BOX", (0, 0), (-1, -1), 0.5, RULE_LIGHT),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (0, 0), 7),
                ("BOTTOMPADDING", (0, 0), (0, 0), 1),
                ("TOPPADDING", (0, 1), (0, 1), 1),
                ("BOTTOMPADDING", (0, 1), (0, 1), 7),
            ]
        )
    )
    return tbl


def make_data_table(
    spec: TableSpec,
    styles: dict[str, ParagraphStyle],
    avail_width: float,
) -> KeepTogether:
    col_count = len(spec.headers)
    if spec.col_widths and len(spec.col_widths) == col_count:
        total = sum(spec.col_widths)
        widths = [avail_width * (w / total) for w in spec.col_widths]
    else:
        widths = [avail_width / col_count] * col_count

    data: list[list[Paragraph]] = [[Paragraph(html_escape(h, quote=False), styles["th"]) for h in spec.headers]]
    for row in spec.rows:
        data.append([Paragraph(html_escape(cell, quote=False), styles["td"]) for cell in row])

    tbl = Table(data, colWidths=widths, repeatRows=1)
    tbl_cmds: list[tuple[Any, ...]] = [
        ("BACKGROUND", (0, 0), (-1, 0), BG_HEADER),
        ("GRID", (0, 0), (-1, -1), 0.45, RULE_LIGHT),
        ("BOX", (0, 0), (-1, -1), 0.8, RULE_STRONG),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]
    for r_idx in range(1, len(data)):
        if r_idx % 2 == 0:
            tbl_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), BG_ALT_ROW))
    tbl.setStyle(TableStyle(tbl_cmds))

    return KeepTogether([Paragraph(html_escape(spec.caption, quote=False), styles["table_caption"]), tbl, Spacer(1, 7)])


def render_document(doc_spec: DocSpec, output_dir: Path, styles: dict[str, ParagraphStyle]) -> dict[str, Any]:
    out_path = output_dir / doc_spec.filename
    margin = 0.65 * inch
    avail_width = LETTER[0] - 2 * margin

    pdf = SimpleDocTemplate(
        str(out_path),
        pagesize=LETTER,
        leftMargin=margin,
        rightMargin=margin,
        topMargin=0.72 * inch,
        bottomMargin=0.68 * inch,
        title=doc_spec.title,
        author=COMPANY_NAME,
        subject=f"{doc_spec.doc_code} ({doc_spec.version}) - {doc_spec.category}",
        invariant=1,
    )

    story: list[Any] = []

    eyebrow_color = ACCENT_RED if "RESTRICTED" in doc_spec.classification else (
        ACCENT_AMBER if "AMENDMENT" in doc_spec.classification else ACCENT_BLUE
    )
    eyebrow_style = ParagraphStyle("EyebrowDyn", parent=styles["eyebrow"], textColor=eyebrow_color)
    story.append(
        Paragraph(
            html_escape(
                f"{COMPANY_NAME.upper()}  •  {doc_spec.category.upper()} GOVERNANCE  •  {doc_spec.doc_code} ({doc_spec.version.upper()})",
                quote=False,
            ),
            eyebrow_style,
        )
    )
    story.append(Paragraph(html_escape(doc_spec.title, quote=False), styles["title"]))
    story.append(Paragraph(html_escape(doc_spec.subtitle, quote=False), styles["subtitle"]))
    story.append(HRFlowable(width="100%", thickness=1.4, color=RULE_STRONG, spaceBefore=0, spaceAfter=8))

    eff_end = doc_spec.effective_to or "Active Indefinitely"
    supersedes_label = doc_spec.supersedes or "None (Initial Baseline)"
    roles_label = ", ".join(doc_spec.access_roles)

    meta_rows = [
        [
            Paragraph("DOCUMENT ID", styles["meta_label"]),
            Paragraph("VERSION", styles["meta_label"]),
            Paragraph("EFFECTIVE FROM", styles["meta_label"]),
            Paragraph("EFFECTIVE TO", styles["meta_label"]),
        ],
        [
            Paragraph(doc_spec.doc_code, styles["meta_value"]),
            Paragraph(doc_spec.version, styles["meta_value"]),
            Paragraph(doc_spec.effective_from, styles["meta_value"]),
            Paragraph(eff_end, styles["meta_value"]),
        ],
        [
            Paragraph("SUPERSEDES", styles["meta_label"]),
            Paragraph("CLASSIFICATION", styles["meta_label"]),
            Paragraph("AUTHORIZED ROLES", styles["meta_label"]),
            Paragraph("REVIEW CYCLE", styles["meta_label"]),
        ],
        [
            Paragraph(supersedes_label, styles["meta_value"]),
            Paragraph(doc_spec.classification, styles["meta_value"]),
            Paragraph(roles_label, styles["meta_value"]),
            Paragraph(doc_spec.review_cycle, styles["meta_value"]),
        ],
    ]
    meta_tbl = Table(meta_rows, colWidths=[avail_width * 0.25] * 4)
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BG_SUBTLE),
                ("GRID", (0, 0), (-1, -1), 0.4, RULE_LIGHT),
                ("BOX", (0, 0), (-1, -1), 0.8, RULE_STRONG),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
                ("TOPPADDING", (0, 0), (-1, 0), 4),
                ("BOTTOMPADDING", (0, 0), (-1, 0), 1),
                ("TOPPADDING", (0, 1), (-1, 1), 1),
                ("BOTTOMPADDING", (0, 1), (-1, 1), 5),
                ("TOPPADDING", (0, 2), (-1, 2), 4),
                ("BOTTOMPADDING", (0, 2), (-1, 2), 1),
                ("TOPPADDING", (0, 3), (-1, 3), 1),
                ("BOTTOMPADDING", (0, 3), (-1, 3), 5),
            ]
        )
    )
    story.append(meta_tbl)
    story.append(Spacer(1, 8))

    # Executive summary strip
    story.append(make_callout("info", "EXECUTIVE SUMMARY & POLICY INTENT", doc_spec.summary, styles, avail_width))
    story.append(Spacer(1, 6))

    if "RESTRICTED" in doc_spec.classification:
        story.append(
            make_callout(
                "restricted",
                "STRICT ACCESS CONTROL NOTICE",
                f"Distribution restricted exclusively to authorized principals holding role tags [{roles_label}]. "
                "Unauthorized access, copying, caching, or summarization across role boundaries is prohibited under "
                "Meridian Security Control SEC-CTL-01 and audited automatically.",
                styles,
                avail_width,
            )
        )
        story.append(Spacer(1, 4))

    if doc_spec.supersedes:
        story.append(
            make_callout(
                "amendment",
                f"TEMPORAL AMENDMENT NOTICE — SUPERSEDES {doc_spec.supersedes}",
                f"Effective {doc_spec.effective_from}, this revision ({doc_spec.doc_code} {doc_spec.version}) "
                f"supersedes and replaces {doc_spec.supersedes} in its entirety for all compliance determinations "
                "on or after the effective date. Historical audits prior to this date remain governed by the prior version.",
                styles,
                avail_width,
            )
        )
        story.append(Spacer(1, 4))

    # Sections
    for sec in doc_spec.sections:
        if sec.page_break_before:
            story.append(PageBreak())

        story.append(Paragraph(html_escape(f"§{sec.number}  {sec.title}", quote=False), styles["h2"]))
        story.append(HRFlowable(width="100%", thickness=0.5, color=RULE_LIGHT, spaceBefore=0, spaceAfter=5))

        if sec.callout:
            ckind, ctitle, cbody = sec.callout
            story.append(make_callout(ckind, ctitle, cbody, styles, avail_width))
            story.append(Spacer(1, 5))

        for para in sec.paragraphs:
            story.append(Paragraph(html_escape(para, quote=False), styles["body"]))

        for bullet in sec.bullets:
            story.append(Paragraph(html_escape(f"• {bullet}", quote=False), styles["bullet"]))

        if sec.table:
            story.append(make_data_table(sec.table, styles, avail_width))

    # Document approval block
    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.8, color=RULE_STRONG, spaceBefore=4, spaceAfter=6))
    sig_rows = [
        [
            Paragraph(f"<b>Policy Owner:</b><br/>{html_escape(doc_spec.owner, quote=False)}", styles["sig_cell"]),
            Paragraph(f"<b>Final Approver:</b><br/>{html_escape(doc_spec.approver, quote=False)}", styles["sig_cell"]),
            Paragraph(
                f"<b>Control Reference:</b><br/>{html_escape(doc_spec.doc_code, quote=False)}-{html_escape(doc_spec.version.upper(), quote=False)}<br/>"
                f"Tenant: {html_escape(TENANT_ID, quote=False)}",
                styles["sig_cell"],
            ),
        ]
    ]
    sig_tbl = Table(sig_rows, colWidths=[avail_width * 0.36, avail_width * 0.38, avail_width * 0.26])
    sig_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), BG_SUBTLE),
                ("BOX", (0, 0), (-1, -1), 0.6, RULE_LIGHT),
                ("INNERGRID", (0, 0), (-1, -1), 0.4, RULE_LIGHT),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(sig_tbl)

    pdf.build(
        story,
        canvasmaker=lambda *args, **kwargs: MeridianCanvas(*args, doc_meta=doc_spec, **kwargs),
    )

    # Verify generated PDF structure and count pages with pypdf
    reader = PdfReader(str(out_path))
    page_count = len(reader.pages)
    if page_count < 2:
        raise RuntimeError(f"Generated PDF {doc_spec.filename} has only {page_count} page(s); minimum is 2.")
    sha256_hex = hashlib.sha256(out_path.read_bytes()).hexdigest()

    return {
        "filename": doc_spec.filename,
        "doc_code": doc_spec.doc_code,
        "version": doc_spec.version,
        "title": doc_spec.title,
        "category": doc_spec.category,
        "classification": doc_spec.classification,
        "access_roles": doc_spec.access_roles,
        "effective_from": doc_spec.effective_from,
        "effective_to": doc_spec.effective_to,
        "supersedes": doc_spec.supersedes,
        "page_count": page_count,
        "sha256": sha256_hex,
        "size_bytes": out_path.stat().st_size,
        "tenant_id": TENANT_ID,
    }


def build_corpus_specs() -> list[DocSpec]:
    """Return specifications for all 14 Meridian Cloud Systems compliance PDFs."""
    return [
        # 1. POL-HR-001-v1
        DocSpec(
            filename="POL-HR-001-v1.pdf",
            doc_code="POL-HR-001",
            version="v1",
            title="Remote Work & Home Office Stipend Policy (2024)",
            subtitle="Employee Eligibility, Ergonomic Equipment Allowances, Connectivity Reimbursement & Core Hours",
            category="HR",
            classification="INTERNAL - ALL EMPLOYEES",
            access_roles=["public_employee"],
            effective_from="2024-01-01",
            effective_to="2026-02-28",
            supersedes=None,
            owner="VP of People Operations",
            approver="Chief People Officer & CFO",
            review_cycle="Annual (Fiscal Q1)",
            summary=(
                "Establishes Meridian Cloud Systems' 2024 remote-first workplace model, providing every eligible "
                "full-time employee with a $2,000/year home office stipend, $150/month home internet reimbursement, "
                "and standardized core collaboration hours from 10:00–15:00 UTC."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Scope & Remote-First Eligibility",
                    paragraphs=[
                        "This policy applies to all full-time salaried employees and fixed-term direct contractors "
                        "classified under the Meridian Cloud Systems global payroll entity. Under the 2024 operating "
                        "charter, Meridian operates as a remote-first organization: employees may elect to work from "
                        "their primary residence regardless of proximity to a corporate hub (San Francisco, New York, "
                        "London, or Tokyo). No mandatory in-office attendance quota applies under this baseline policy.",
                        "Employees relocating across national tax jurisdictions must notify People Operations at least "
                        "45 calendar days in advance so payroll withholding, statutory benefits, and export-control "
                        "assessments can be completed prior to the move date. Temporary international remote work is "
                        "permitted for up to 30 business days per rolling 12-month period with manager approval.",
                    ],
                    bullets=[
                        "Full-time employees are eligible immediately on Day 1 following completion of onboarding verification.",
                        "Part-time employees working 20–30 hours per week receive prorated stipend amounts at 60% of standard caps.",
                        "Paid interns and seasonal contractors receive a one-time $500 ergonomic starter allowance rather than the annual stipend.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Home Office Stipend & Internet Reimbursement",
                    paragraphs=[
                        "To maintain safe, ergonomic, and reliable remote workspaces, Meridian reimburses eligible "
                        "hardware, furniture, and connectivity expenses up to $2,000 per calendar year for the home "
                        "office stipend, renewed annually on January 1. Unused annual balances do not roll over into "
                        "subsequent fiscal years and are not convertible to cash compensation.",
                        "In addition to the annual home office stipend, Meridian provides a dedicated monthly home "
                        "internet reimbursement capped at $150/month per employee. Reimbursement requires an itemized "
                        "ISP invoice listing the employee's name, service address, billing period, and broadband tier. "
                        "Mobile phone data plans are eligible under this $150/month combined ceiling only when serving "
                        "as an approved backup failover connection.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Expense Eligibility & Annual Reimbursement Matrix",
                    page_break_before=True,
                    paragraphs=[
                        "All purchases submitted against the $2,000/year home office stipend or $150/month internet "
                        "allowance must be filed through the Meridian Expense Portal within 30 calendar days of the "
                        "receipt date using cost center code HR-REM-2024. Equipment purchased with company funds "
                        "exceeding $350 per individual item remains Meridian property if employment ends within 12 "
                        "months of purchase.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Home Office & Connectivity Eligibility Matrix (2024 Baseline)",
                        headers=["Expense Category", "Annual / Monthly Cap", "Eligible Items", "Documentation Required", "Approval Level"],
                        rows=[
                            ["Ergonomic Furniture", "$2,000/year (shared pool)", "Height-adjustable desk, ergonomic chair, monitor arm, footrest", "Itemized vendor receipt & SKU", "Auto-approved under $750"],
                            ["Peripherals & Display", "$2,000/year (shared pool)", "External monitor (up to 38 in), mechanical keyboard, mouse, webcam, lighting", "Vendor invoice with serial number", "Manager approval over $750"],
                            ["Home Internet Service", "$150/month", "Fiber, cable, or fixed wireless broadband (min 100 Mbps down)", "Monthly ISP statement showing name & address", "Auto-approved via Finance"],
                            ["Coworking Day Passes", "$600/year sub-limit", "On-demand desks at approved shared office networks during travel", "Dated pass receipt & location code", "Direct Manager"],
                            ["Acoustics & UPS Backup", "$2,000/year (shared pool)", "Noise-canceling headset, acoustic panels, UPS battery backup", "Itemized vendor receipt", "Auto-approved under $350"],
                        ],
                        col_widths=[1.3, 1.25, 2.0, 1.45, 1.2],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Core Collaboration Hours & Asynchronous Norms",
                    paragraphs=[
                        "Because engineering, product, and legal teams operate across North America, Europe, and APAC, "
                        "Meridian maintains standardized core collaboration hours of 10:00–15:00 UTC Monday through "
                        "Friday. Employees are expected to be reachable for synchronous reviews, incident bridges, "
                        "and scheduled cross-functional meetings during this 5-hour overlap window unless covered by "
                        "approved regional shift exemptions or paid time off.",
                        "All architecture decisions, policy clarifications, and customer escalations must be documented "
                        "in writing within 24 hours so colleagues outside immediate timezone overlap maintain complete "
                        "context without late-night meeting attendance.",
                    ],
                ),
                SectionSpec(
                    number="3.1",
                    title="Workspace Security & Exceptions Process",
                    paragraphs=[
                        "Employees working remotely must use company-issued endpoints encrypted with full-disk "
                        "FileVault/BitLocker, connect via corporate SSO when accessing staging or production services, "
                        "and lock unattended screens within 2 minutes of inactivity. Shared household members may not "
                        "use Meridian laptops or access printed customer documentation.",
                        "Requests for medical ergonomic accommodations exceeding the $2,000/year cap must include an "
                        "occupational therapist recommendation submitted confidentially to People Operations under "
                        "tracking code HR-ADA-01. All exceptions expire annually unless formally renewed.",
                    ],
                ),
            ],
        ),
        # 2. POL-HR-001-v2
        DocSpec(
            filename="POL-HR-001-v2.pdf",
            doc_code="POL-HR-001",
            version="v2",
            title="Amendment 2026-A: Remote Work & Home Office Stipend",
            subtitle="Updated Hybrid Attendance Mandate, Reduced $500/year Stipend & $75/month Internet Cap",
            category="HR",
            classification="AMENDMENT - ALL EMPLOYEES",
            access_roles=["public_employee"],
            effective_from="2026-03-01",
            effective_to=None,
            supersedes="POL-HR-001-v1",
            owner="VP of People Operations",
            approver="CEO, CFO & Chief People Officer",
            review_cycle="Semi-Annual",
            summary=(
                "Supersedes POL-HR-001 v1 effective March 1, 2026. Reduces the home office stipend from $2,000/year "
                "to $500/year (one-time refresh every 24 months), caps internet reimbursement at $75/month, and "
                "mandates 3 days/week hybrid attendance for employees residing within 35 miles of a Meridian office."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Supersession & Hybrid Workplace Mandate",
                    paragraphs=[
                        "Effective March 1, 2026, Amendment 2026-A formally supersedes and retires POL-HR-001 v1 "
                        "(2024 Remote Work & Home Office Stipend Policy). All prior expense rules, stipend limits, "
                        "and unlimited remote-first designations expire on February 28, 2026 at 23:59 UTC. Receipts "
                        "dated on or before February 28, 2026 may be submitted through March 15, 2026 under legacy limits.",
                        "Under the 2026 hybrid operating model, all employees whose primary residence lies within "
                        "35 miles (driving or rail distance verified via HRIS geocoding) of a Meridian corporate hub "
                        "(San Francisco, New York, London, or Tokyo) are required to work on-site a minimum of "
                        "3 days/week (Tuesday, Wednesday, and Thursday designated anchor days). Employees residing "
                        "outside the 35-mile radius remain classified as Designated Remote unless reassigned.",
                    ],
                    bullets=[
                        "In-office attendance is tracked at the aggregate team level for space planning and fire-safety compliance.",
                        "Written exemption requests for medical, caregiving, or specialized talent retention require SVP + CPO sign-off.",
                        "Core synchronous collaboration hours remain 10:00–15:00 UTC for cross-region coordination.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Revised Home Office Stipend & Internet Cap",
                    paragraphs=[
                        "Effective March 1, 2026, the annual home office stipend is reduced to $500/year, strictly "
                        "structured as a one-time refresh allowance eligible once every 24 months per employee "
                        "(i.e., employees who utilized the prior 2024/2025 $2,000 stipend must wait until 24 months "
                        "have elapsed since their last major furniture claim before requesting a new refresh). "
                        "Designated Hybrid employees receive corporate-supplied monitors and ergonomic seating in-office "
                        "and may apply the $500/year refresh solely to peripherals under cost center HR-HYB-2026.",
                        "Monthly home internet reimbursement is capped at $75/month effective with the March 2026 "
                        "billing cycle (down from $150/month under v1). Mobile phone hotspot or cellular plan add-ons "
                        "are no longer eligible for standalone internet reimbursement without written VP approval.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Updated Expense Eligibility & Allowance Table (2026-A)",
                    page_break_before=True,
                    paragraphs=[
                        "Table 2.1 replaces the 2024 eligibility matrix in its entirety. Finance will automatically "
                        "cap any submitted reimbursement exceeding these thresholds without exception unless covered "
                        "by an approved HR-ADA-01 accommodation plan.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Updated Home Office & Connectivity Eligibility Matrix (Effective 2026-03-01)",
                        headers=["Expense Category", "Amended Cap (2026-A)", "Prior v1 Cap", "Refresh / Eligibility Rule", "Approval Level"],
                        rows=[
                            ["Home Office Stipend", "$500/year (24-mo refresh)", "$2,000/year", "One-time refresh every 24 months; peripherals & minor ergonomics", "Manager approval required"],
                            ["Ergonomic Furniture", "Excluded (office provided)", "$2,000/year pool", "Provided on-site for 35-mile hybrid staff; exception for Designated Remote", "VP People Ops exception"],
                            ["Home Internet Service", "$75/month max", "$150/month", "Primary residential broadband invoice required; excludes mobile add-ons", "Auto-approved via Finance"],
                            ["Coworking Day Passes", "Discontinued ($0)", "$600/year", "Hybrid employees must use Meridian hubs; travel passes require Travel Policy", "Not eligible"],
                            ["Headsets & UPS Backup", "$500/year (shared refresh)", "$2,000/year pool", "Counts toward 24-month $500 refresh limit; receipt required within 30 days", "Manager approval"],
                        ],
                        col_widths=[1.25, 1.45, 1.05, 2.2, 1.25],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Transition Rules, Audit & Non-Compliance",
                    paragraphs=[
                        "Employees who purchase home office equipment between January 1, 2026 and February 28, 2026 "
                        "remain eligible for reimbursement under POL-HR-001 v1 up to the prorated two-month window "
                        "limit ($333.33) or previously pre-approved purchase orders signed before December 15, 2025. "
                        "Any purchase invoiced on or after March 1, 2026 is evaluated strictly under Amendment 2026-A.",
                        "Persistent failure to meet the 3 days/week hybrid attendance requirement for employees within "
                        "35 miles of an office without an active exemption will trigger manager coaching, followed by "
                        "formal corrective review under the Employee Handbook §4.7.",
                    ],
                ),
                SectionSpec(
                    number="3.1",
                    title="Tax Treatment & Corporate Equipment Return",
                    paragraphs=[
                        "Reimbursements submitted as accountable plan business expenses with itemized receipts are "
                        "non-taxable in the United States, United Kingdom, and European Union jurisdictions to the "
                        "extent permitted by local tax law. Non-itemized credit card summaries are rejected automatically.",
                        "Upon voluntary separation or termination, any single asset valued above $250 reimbursed under "
                        "either v1 or v2 within the preceding 18 months must be returned via prepaid courier within "
                        "14 calendar days of the final employment date.",
                    ],
                ),
            ],
        ),
        # 3. POL-SEC-004-v1
        DocSpec(
            filename="POL-SEC-004-v1.pdf",
            doc_code="POL-SEC-004",
            version="v1",
            title="SOC 2 Type II Access Control & Incident Escalation Standard (2024)",
            subtitle="Authentication Controls, Static SSH Key Rotation, MFA Methods & Breach Response SLAs",
            category="Security",
            classification="INTERNAL - ENGINEERING",
            access_roles=["public_employee", "engineering"],
            effective_from="2024-01-01",
            effective_to="2025-06-30",
            supersedes=None,
            owner="Chief Information Security Officer (CISO)",
            approver="Security Steering Committee",
            review_cycle="Annual",
            summary=(
                "Defines Meridian's 2024 SOC 2 Type II security controls including the 4-hour SEV-1 breach "
                "notification SLA, 90-day static SSH key rotation cycle, permitted SMS or TOTP MFA tokens, "
                "and standardized incident severity control codes (ERR-AUTH-401, SEC-CTL-12)."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Authentication, MFA & Control SEC-CTL-12",
                    paragraphs=[
                        "Under Trust Services Criteria CC6.1 and CC6.2, all Meridian Cloud Systems corporate accounts, "
                        "source-control repositories, and cloud management consoles must enforce multi-factor "
                        "authentication (MFA). Under this 2024 standard, employees may enroll using either SMS "
                        "one-time passcodes (OTP) or RFC 6238 time-based one-time password (TOTP) authenticator "
                        "applications. Hardware security keys are recommended for privileged administrators but remain optional.",
                        "Failed interactive login attempts exceeding five consecutive occurrences within 15 minutes "
                        "generate event code ERR-AUTH-401 in the centralized SIEM and trigger a 30-minute automatic "
                        "account lockout governed by security control SEC-CTL-12. Repeated ERR-AUTH-401 bursts from "
                        "an unrecognized ASN require immediate pager notification to the on-call Security Engineer.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Production SSH Key Lifecycle",
                    paragraphs=[
                        "Authorized Site Reliability Engineers and Platform Operators may access bastion-gated "
                        "production hosts using static ED25519 or RSA-4096 SSH key pairs registered in the internal "
                        "identity directory. Production SSH keys must be rotated every 90 days. Keys older than 90 days "
                        "are flagged for automated revocation within 7 business days during the quarterly access review.",
                        "Shared SSH private keys across engineers are strictly prohibited. All bastion sessions must "
                        "record full terminal transcripts and ship audit entries to immutable WORM storage retained for "
                        "365 calendar days to satisfy external SOC 2 Type II auditors.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Incident Severity & Notification SLA Matrix (2024)",
                    page_break_before=True,
                    paragraphs=[
                        "Security and availability incidents are classified into four severity tiers at initial triage. "
                        "For SEV-1 critical security incidents or confirmed customer data exposure, the mandatory "
                        "initial customer and executive notification SLA is 4 hours from confirmed detection. "
                        "Post-incident root cause analyses (RCAs) must be delivered within 5 business days.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — SOC 2 Incident Severity, Control Codes & SLA Matrix (2024 Standard)",
                        headers=["Severity", "Trigger Example & Control Code", "Initial Notification SLA", "External Update Cadence", "Owner"],
                        rows=[
                            ["SEV-1 (Critical)", "Confirmed data breach, production outage, mass ERR-AUTH-401 takeover", "4 hours (internal & external)", "Every 2 hours until resolved", "CISO & VP Eng"],
                            ["SEV-2 (High)", "Degraded auth latency, SEC-CTL-12 lockout bypass, single-tenant impact", "8 hours", "Every 6 hours", "On-Call SRE Lead"],
                            ["SEV-3 (Medium)", "Non-prod key exposure past 90-day rotation, missing audit log alert", "24 hours", "Daily business update", "Security Ops"],
                            ["SEV-4 (Low)", "Informational scanner finding, expired staging token", "5 business days", "Next sprint triage", "Service Owner"],
                        ],
                        col_widths=[1.05, 2.35, 1.35, 1.25, 1.0],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Quarterly Access Reviews & Evidence Retention",
                    paragraphs=[
                        "System owners must certify all privileged IAM roles, VPN memberships, and bastion SSH key "
                        "assignments every 90 days. Stale accounts belonging to terminated personnel must be disabled "
                        "within 24 hours of HRIS status change and verified by automated SCIM reconciliation logs.",
                        "All SOC 2 evidence artifacts—including ERR-AUTH-401 lockout reports, SEC-CTL-12 policy test "
                        "outputs, and quarterly key rotation attestations—are archived in the Compliance Vault for "
                        "at least 3 years.",
                    ],
                ),
            ],
        ),
        # 4. POL-SEC-004-v2
        DocSpec(
            filename="POL-SEC-004-v2.pdf",
            doc_code="POL-SEC-004",
            version="v2",
            title="SOC 2 Type II Security Standard (2025 Revision)",
            subtitle="72-Minute SEV-1 SLA, SMS MFA Prohibition, FIDO2/WebAuthn & Ephemeral 4-Hour OIDC Certs",
            category="Security",
            classification="AMENDMENT - ENGINEERING",
            access_roles=["public_employee", "engineering"],
            effective_from="2025-07-01",
            effective_to=None,
            supersedes="POL-SEC-004-v1",
            owner="Chief Information Security Officer (CISO)",
            approver="CEO, General Counsel & Security Steering Committee",
            review_cycle="Semi-Annual",
            summary=(
                "Supersedes POL-SEC-004 v1 effective July 1, 2025. Tightens SEV-1 breach notification SLA to "
                "72 minutes (internal) and 24 hours (external), bans SMS MFA in favor of FIDO2/WebAuthn hardware "
                "keys, and mandates ephemeral 4-hour OIDC certificates replacing all static SSH keys."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Mandatory FIDO2/WebAuthn MFA & SMS Prohibition",
                    paragraphs=[
                        "Effective July 1, 2025, SMS one-time passcodes and unphishable-weak voice OTPs are "
                        "permanently banned across all Meridian production, corporate SSO, source-control, and "
                        "financial systems due to SIM-swapping and real-time AiTM phishing risks. Legacy TOTP "
                        "applications are deprecated for privileged roles and retained solely as a temporary break-glass "
                        "backup stored in the corporate hardware vault.",
                        "All employees and engineering contractors must enroll two distinct phishing-resistant "
                        "FIDO2/WebAuthn hardware security keys (primary + backup YubiKey 5 or equivalent FIPS-validated "
                        "authenticator). Under strengthened control SEC-CTL-12, any unauthorized fallback request or "
                        "five consecutive failures emits SIEM alert ERR-AUTH-401, triggers immediate session revocation "
                        "across OIDC refresh tokens, and locks the identity within 60 seconds (down from 30 minutes).",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Ephemeral 4-Hour OIDC Certificates (Control SEC-CTL-19)",
                    paragraphs=[
                        "Static long-lived SSH keys (including the 90-day rotated keys permitted under POL-SEC-004 v1) "
                        "are strictly prohibited in all production and staging VPCs starting July 1, 2025. Access to "
                        "bastion hosts, Kubernetes API servers, and database admin tunnels now requires short-lived "
                        "ephemeral OIDC X.509/SSH certificates issued by the internal certificate authority with a "
                        "maximum TTL of 4 hours.",
                        "Certificates are minted solely after fresh FIDO2/WebAuthn hardware touch verification and "
                        "endpoint posture attestation (disk encryption active, EDR agent heartbeat < 10 minutes). "
                        "Upon expiration at the 4-hour boundary, open administrative tunnels terminate automatically "
                        "and require re-authentication.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Tightened Incident Severity & Breach Notification SLA (2025)",
                    page_break_before=True,
                    paragraphs=[
                        "To align with enterprise financial contracts and GDPR/NIS2 expectations, SEV-1 breach "
                        "notification timelines are sharply tightened relative to v1: internal escalation to the CISO, "
                        "General Counsel, and Executive Incident Bridge must occur within 72 minutes of initial "
                        "detection, and formal external customer breach notification must be dispatched within 24 hours "
                        "(or earlier if a customer MSA specifies a stricter deadline).",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Updated SOC 2 Incident Severity & SLA Matrix (Effective 2025-07-01)",
                        headers=["Severity", "Trigger Example & Control Code", "Internal SLA", "External Customer SLA", "Prior v1 SLA"],
                        rows=[
                            ["SEV-1 (Critical)", "Breach, active intrusion, ERR-AUTH-401 credential stuffing wave", "72 minutes", "24 hours", "4 hours combined"],
                            ["SEV-2 (High)", "SEC-CTL-12 bypass attempt, SEC-CTL-19 cert mint outage", "2 hours", "12 hours", "8 hours"],
                            ["SEV-3 (Medium)", "Single non-prod posture drift, unencrypted temp volume", "12 hours", "48 hours", "24 hours"],
                            ["SEV-4 (Low)", "Informational audit note, documentation gap", "3 business days", "Quarterly summary", "5 business days"],
                        ],
                        col_widths=[1.05, 2.25, 1.0, 1.25, 1.15],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Migration Verification & Automated Enforcement",
                    paragraphs=[
                        "Platform Security runs daily automated scans verifying that zero static authorized_keys "
                        "entries remain on production EC2 instances, EKS worker nodes, or jump hosts. Any instance "
                        "accepting a static SSH key triggers a SEV-2 ticket tagged SEC-CTL-19 and undergoes automated "
                        "quarantine from load balancers after 4 hours unless remediated.",
                        "Quarterly external penetration testing includes simulated SMS-phishing and session-token "
                        "replay tests. Test findings of High or Critical severity must follow the patch timelines "
                        "mandated in POL-ENG-015 v1 (Critical: 24h, High: 7d).",
                    ],
                ),
            ],
        ),
        # 5. POL-ENG-009-v1
        DocSpec(
            filename="POL-ENG-009-v1.pdf",
            doc_code="POL-ENG-009",
            version="v1",
            title="Production LLM & Third-Party AI Data Governance Policy",
            subtitle="Approved External Models, Zero-Data-Retention (ZDR) Requirements & Data Tier Classification",
            category="Engineering",
            classification="INTERNAL - ENG & LEGAL",
            access_roles=["engineering", "legal"],
            effective_from="2025-01-15",
            effective_to=None,
            supersedes=None,
            owner="VP of Platform Engineering & AI Safety Lead",
            approver="General Counsel & CISO",
            review_cycle="Quarterly",
            summary=(
                "Governs all production and developer usage of Large Language Models and external AI APIs. "
                "Strictly prohibits sending Tier-1 PII or customer telemetry to external LLM endpoints without "
                "a signed Zero-Data-Retention (ZDR) addendum and defines the approved model registry."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Data Classification Tiers & Zero-Data-Retention Mandate",
                    paragraphs=[
                        "Meridian classifies all payloads routed to machine learning or LLM inference endpoints into "
                        "four tiers: Tier-0 (Public documentation & open-source code), Tier-1 (Customer PII, regulated "
                        "financial/healthcare records, credentials, or raw customer telemetry), Tier-2 (Internal "
                        "non-confidential source code & product analytics), and Tier-3 (Restricted M&A, legal privilege, "
                        "or executive restructuring documents).",
                        "Transmitting Tier-1 PII or customer telemetry to ANY external LLM endpoint is strictly "
                        "prohibited unless Legal has countersigned a binding Zero-Data-Retention (ZDR) addendum "
                        "guaranteeing (a) zero storage of prompts or completions beyond ephemeral inference memory, "
                        "(b) explicit prohibition against model training or human annotation review, and (c) regional "
                        "inference pinning aligned with the customer's contractual residency.",
                    ],
                    bullets=[
                        "Tier-3 restricted content (including Project Borealis and M&A materials) may only run on self-hosted VPC models.",
                        "All prompt/completion audit logs must redact API keys, SSNs, bearer tokens, and payment PANs before persistence.",
                        "Production inference gateways must enforce model allow-lists via infrastructure-as-code policy checks.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Approved External & Self-Hosted Model Registry",
                    page_break_before=True,
                    paragraphs=[
                        "Engineering teams may invoke only the approved model identifiers listed in Table 1.2. "
                        "Deploying unapproved model endpoints or personal consumer AI subscriptions with company "
                        "data violates Acceptable Use Policy §3.4 and triggers immediate key revocation.",
                    ],
                    table=TableSpec(
                        caption="Table 1.2 — Approved LLM Model Codes, Context Limits & Permitted Data Tiers",
                        headers=["Model Code", "Provider / Hosting", "Max Context", "Max Data Tier", "ZDR Addendum Status"],
                        rows=[
                            ["llama-3.3-70b-versatile", "Groq Cloud (US ZDR)", "128k tokens", "Tier-1 (with ZDR)", "Executed (ZDR-2025-01)"],
                            ["gemini-2.5-flash", "Google Vertex (VPC)", "1M tokens", "Tier-1 (with ZDR)", "Executed (ZDR-2025-02)"],
                            ["gpt-4.1-mini", "Azure OpenAI (Private)", "128k tokens", "Tier-2 Internal", "Pending EU addendum"],
                            ["BAAI/bge-small-en-v1.5", "Self-Hosted (FastEmbed)", "512 tokens", "Tier-3 Restricted OK", "Local VPC (No egress)"],
                            ["BAAI/bge-reranker-base", "Self-Hosted (ONNX/Torch)", "512 tokens", "Tier-3 Restricted OK", "Local VPC (No egress)"],
                            ["claude-3.7-sonnet", "AWS Bedrock (eu-central-1)", "200k tokens", "Tier-1 (EU pinned)", "Executed (ZDR-2025-04)"],
                        ],
                        col_widths=[1.55, 1.5, 0.9, 1.35, 1.4],
                    ),
                ),
                SectionSpec(
                    number="2.1",
                    title="Fine-Tuning Restrictions & Customer Opt-Out Enforcement",
                    paragraphs=[
                        "Customer logs, prompt histories, uploaded contracts, and enterprise tenant documents may "
                        "NEVER be included in shared foundation-model fine-tuning datasets or third-party vendor "
                        "evaluation pipelines. Where tenant agreements impose explicit bans (for example, Helios "
                        "BioLabs MSA §7.2), pipeline DAGs must check the tenant_ai_opt_out flag prior to exporting "
                        "even anonymized latency telemetry.",
                        "Internal reranker or retrieval evaluation adapters (such as LoRA/QLoRA checkpoints) may only "
                        "be trained on approved synthetic datasets or explicitly authorized internal policy corpora "
                        "isolated within the training VPC.",
                    ],
                ),
                SectionSpec(
                    number="2.2",
                    title="Vendor Onboarding & Annual ZDR Re-Certification",
                    paragraphs=[
                        "New AI providers must pass Security Architecture Review, SOC 2 Type II validation, and "
                        "Legal DPA/ZDR execution prior to production credential issuance. Existing ZDR addenda are "
                        "re-certified every 12 months. Any vendor modifying its retention window or subprocessor "
                        "training terms must be rotated off production traffic within 72 hours.",
                    ],
                ),
            ],
        ),
        # 6. POL-LEG-012-v1
        DocSpec(
            filename="POL-LEG-012-v1.pdf",
            doc_code="POL-LEG-012",
            version="v1",
            title="GDPR Data Processing Addendum (DPA) & Subprocessor Rules (2024)",
            subtitle="Standard Contractual Clauses, 30-Day Subprocessor Notice, Liability Cap & EU Residency",
            category="Legal",
            classification="CONFIDENTIAL - LEGAL ONLY",
            access_roles=["legal"],
            effective_from="2024-01-01",
            effective_to="2025-11-30",
            supersedes=None,
            owner="Data Protection Officer (DPO)",
            approver="General Counsel",
            review_cycle="Annual",
            summary=(
                "Governs Meridian's 2024 EU/EEA GDPR Data Processing Addendum terms: requires 30-day prior "
                "notice before onboarding new EU subprocessors, establishes a standard liability cap equal to "
                "12 months of trailing fees, and mandates EU data residency in AWS eu-central-1 (Frankfurt)."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Data Residency & Subprocessor Change Notice",
                    paragraphs=[
                        "All personal data belonging to EEA, Swiss, and UK data subjects processed under Meridian's "
                        "standard Data Processing Addendum must be stored at rest exclusively within the AWS "
                        "eu-central-1 (Frankfurt, Germany) region. Encryption keys are managed via regional KMS "
                        "stores with logical separation per customer tenant.",
                        "Meridian maintains a published list of authorized subprocessors. Prior to authorizing any "
                        "new EU subprocessor or replacing an existing processor handling EU personal data, Meridian "
                        "must provide enterprise customers with at least 30 days' prior written notice via the "
                        "compliance subscription portal. Customers may register reasonable data-protection objections "
                        "within 15 calendar days of receipt of the notice.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Standard Liability Cap & Cross-Border Transfer Mechanisms",
                    paragraphs=[
                        "Each party's aggregate cumulative liability arising out of or relating to this 2024 DPA—including "
                        "subprocessor errors or accidental data-transfer non-compliance—is strictly limited to the "
                        "standard liability cap of 12 months of trailing fees actually paid or payable by the customer "
                        "immediately preceding the claim event. Neither party is liable for indirect, consequential, "
                        "or speculative regulatory penalties beyond this 12-month cap unless explicitly modified in "
                        "an executed Enterprise Order Form.",
                        "Cross-border transfers outside the EEA rely on the European Commission Standard Contractual "
                        "Clauses (Module Two: Controller-to-Processor) supplemented by Transfer Impact Assessments "
                        "(TIAs) archived by the Office of the DPO.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Authorized EU Subprocessor Schedule (2024)",
                    page_break_before=True,
                    paragraphs=[
                        "Table 2.1 records the baseline authorized subprocessors supporting production hosting, "
                        "transactional messaging, and support workflows for EU-resident tenants during 2024–2025.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Authorized Subprocessor Registry (2024 DPA Baseline)",
                        headers=["Subprocessor", "Processing Activity", "Primary Region", "Transfer Mechanism", "Notice Window"],
                        rows=[
                            ["Amazon Web Services EMEA SARL", "Cloud compute, RDS, S3 object storage", "eu-central-1 (Frankfurt)", "EU Hosting (No transfer)", "30 days prior"],
                            ["Cloudflare Netherlands B.V.", "WAF, DDoS mitigation, TLS termination", "EU Edge PoPs", "SCC Module 2 + DPF", "30 days prior"],
                            ["Datadog Europe SAS", "Infrastructure metrics & anonymized logs", "eu-central-1 (Frankfurt)", "EU Hosting", "30 days prior"],
                            ["Postmark (ActiveCampaign)", "Transactional policy & security emails", "US / EU Relay", "SCC Module 2 + TIA", "30 days prior"],
                        ],
                        col_widths=[1.6, 1.8, 1.25, 1.35, 1.0],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Data Subject Requests & Deletion Timelines",
                    paragraphs=[
                        "Upon termination of a customer subscription, Meridian deletes or irreversibly anonymizes "
                        "all customer personal data within 30 calendar days from primary storage and 60 calendar days "
                        "from encrypted rolling backups. Data Subject Access Requests (DSARs) forwarded by a controller "
                        "are acknowledged within 48 hours and fulfilled within 20 calendar days.",
                    ],
                ),
            ],
        ),
        # 7. POL-LEG-012-v2
        DocSpec(
            filename="POL-LEG-012-v2.pdf",
            doc_code="POL-LEG-012",
            version="v2",
            title="GDPR DPA Amendment: EU AI Act & Subprocessor Liability (2025)",
            subtitle="45-Day Subprocessor Notice, 2x Super-Cap ($2.5M Max) & Mandatory DPIA-EU-2025 Filing",
            category="Legal",
            classification="AMENDMENT - LEGAL ONLY",
            access_roles=["legal"],
            effective_from="2025-12-01",
            effective_to=None,
            supersedes="POL-LEG-012-v1",
            owner="Data Protection Officer (DPO)",
            approver="General Counsel & Chief Risk Officer",
            review_cycle="Semi-Annual",
            summary=(
                "Supersedes POL-LEG-012 v1 effective December 1, 2025. Extends EU subprocessor prior notice "
                "from 30 days to 45 days, introduces a 2x super-cap liability (24 months trailing fees, max $2.5M) "
                "for unauthorized cross-border transfers or AI training breaches, and mandates DPIA-EU-2025."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Extended 45-Day Subprocessor Notice & AI Act Alignment",
                    paragraphs=[
                        "Effective December 1, 2025, this amendment supersedes POL-LEG-012 v1 to satisfy EU AI Act "
                        "high-transparency obligations and heightened enterprise DPA standards. Meridian extends its "
                        "mandatory prior written notice window for adding or replacing any EU subprocessor from "
                        "30 days to 45 days. Customers may exercise a structured objection within 21 calendar days "
                        "of notification; unresolved objections entitle the customer to terminate the affected SKU "
                        "without penalty and receive a pro-rata prepaid refund.",
                        "Primary EU data residency remains anchored strictly in AWS eu-central-1 (Frankfurt). "
                        "In addition, any AI inference or embedding subprocessor touching EU personal data must "
                        "maintain a binding Zero-Data-Retention addendum referencing POL-ENG-009 v1 and pass an "
                        "annual EU AI Act model-card audit.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="2x Super-Cap Liability for Cross-Border & AI Training Breaches",
                    paragraphs=[
                        "While general contractual claims remain capped at 12 months of trailing fees, claims arising "
                        "from (i) unauthorized cross-border transfer of EU personal data outside approved mechanisms "
                        "or (ii) unauthorized ingestion or fine-tuning of customer data into any AI or foundation model "
                        "are subject to a dedicated 2x super-cap liability equal to 24 months of trailing fees, up to "
                        "a hard aggregate maximum of $2.5M ($2,500,000 USD) per customer contract.",
                        "Before deploying any new LLM-powered feature or retrieval pipeline processing EEA personal "
                        "data, Product Engineering and the DPO must jointly execute and sign mandatory Data Protection "
                        "Impact Assessment code DPIA-EU-2025. Production deployment gates automatically block release "
                        "tags lacking an approved DPIA-EU-2025 reference number.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Amended Subprocessor & Liability Comparison Table (2025)",
                    page_break_before=True,
                    paragraphs=[
                        "Table 2.1 documents the material contractual deltas introduced by POL-LEG-012 v2 relative to "
                        "the superseded 2024 baseline and highlights mandatory compliance artifacts.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — GDPR DPA Amendment Delta Matrix (v1 vs v2 Effective 2025-12-01)",
                        headers=["Contract Term", "Prior 2024 Standard (v1)", "Amended 2025 Term (v2)", "Required Control / Filing"],
                        rows=[
                            ["Subprocessor Notice", "30 days prior written notice", "45 days prior written notice", "Portal notice + 21-day objection window"],
                            ["Objection Remedy", "Good-faith discussion only", "Penalty-free termination & pro-rata refund", "Legal DPA Ops Playbook §4.2"],
                            ["Cross-Border / AI Cap", "12 months trailing fees (standard)", "2x super-cap: 24 months fees, max $2.5M", "Signed MSA Rider + Finance accrual"],
                            ["AI DPIA Requirement", "Optional ad-hoc review", "Mandatory pre-release DPIA-EU-2025", "CI/CD Release Gate + DPO signature"],
                            ["EU Data Residency", "eu-central-1 (Frankfurt)", "eu-central-1 (storage + inference pinned)", "Regional VPC & ZDR verification"],
                        ],
                        col_widths=[1.4, 1.65, 2.05, 1.9],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Breach Escalation Coupling & Audit Cooperation",
                    paragraphs=[
                        "Any unauthorized transfer or suspected AI model exposure involving EU data subjects triggers "
                        "a SEV-1 bridge aligned with POL-SEC-004 v2 (72-minute internal escalation to CISO/DPO; 24-hour "
                        "external notice; 72-hour supervisory authority notification per GDPR Article 33). External "
                        "audit requests related to DPIA-EU-2025 filings must be routed exclusively through Legal Counsel.",
                    ],
                ),
            ],
        ),
        # 8. CTR-ENT-042
        DocSpec(
            filename="CTR-ENT-042.pdf",
            doc_code="CTR-ENT-042",
            version="v1",
            title="Master Services Agreement: Apex Financial Corp",
            subtitle="Executed Enterprise Contract — 99.99% Uptime SLA, KMS-BYOK Isolation & §11.4 Termination",
            category="Contract",
            classification="CONFIDENTIAL - LEGAL & EXEC",
            access_roles=["legal", "executive"],
            effective_from="2025-04-01",
            effective_to="2028-03-31",
            supersedes=None,
            owner="VP of Enterprise Legal",
            approver="CFO & General Counsel (Meridian) / SVP Procurement (Apex)",
            review_cycle="Contract Renewal (Q1 2028)",
            summary=(
                "Three-year enterprise Master Services Agreement between Meridian Cloud Systems and Apex Financial "
                "Corp ($1.8M ACV). Establishes a custom 99.99% uptime SLA with 10%/25%/50% tiered service credits, "
                "non-standard 60-day termination for convenience (§11.4), and KMS-BYOK single-tenant key isolation."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Commercial Scope, Term & Annual Contract Value",
                    paragraphs=[
                        "This Master Services Agreement ('Apex MSA', reference CTR-ENT-042) governs Meridian's "
                        "enterprise compliance platform deployment for Apex Financial Corp and its regulated banking "
                        "subsidiaries. The initial contract term runs for 36 months from April 1, 2025 through "
                        "March 31, 2028, billed annually in advance at an Annual Contract Value (ACV) of $1,800,000 USD "
                        "($150,000 monthly fee equivalent for service credit calculations).",
                        "All renewal terms require affirmative mutual written execution at least 60 days before term "
                        "expiration; automatic evergreen renewal is expressly disclaimed by Apex Financial Corp.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Single-Tenant Encryption Key Isolation (KMS-BYOK)",
                    paragraphs=[
                        "Meridian guarantees strict cryptographic isolation for all Apex Financial Corp tenant data, "
                        "vector indexes, audit logs, and object storage blobs using customer-managed keys under "
                        "architecture designation KMS-BYOK. Apex retains exclusive authority to rotate, disable, or "
                        "cryptographically shred its root wrapping key within AWS KMS without Meridian operator "
                        "intervention. Shared multi-tenant master encryption keys may never protect Apex payloads.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Custom 99.99% Uptime SLA & Tiered Service Credit Schedule",
                    page_break_before=True,
                    paragraphs=[
                        "Contrary to Meridian's standard 99.9% platform SLA, Apex Financial Corp receives a custom "
                        "monthly uptime commitment of 99.99% (maximum 4.38 minutes of unplanned downtime per 30-day "
                        "month). Scheduled maintenance requires 14 days' prior notice and is restricted to Sundays "
                        "between 02:00 and 05:00 UTC.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Apex Financial Corp Tiered Service Credit Table (CTR-ENT-042 Exhibit B)",
                        headers=["Monthly Uptime Percentage", "Approx. Unplanned Downtime", "Service Credit (% Monthly Fee)", "Estimated Credit ($)", "Escalation Remedy"],
                        rows=[
                            ["99.99% – 100.00%", "< 4.38 minutes", "0% (Target Met)", "$0", "Standard quarterly review"],
                            ["99.90% – 99.989%", "4.39 – 43.8 minutes", "10% monthly fee", "$15,000", "Written RCA within 3 business days"],
                            ["99.50% – 99.899%", "43.9 – 216 minutes", "25% monthly fee", "$37,500", "Executive bridge + CAPA plan"],
                            ["Below 99.50%", "> 216 minutes", "50% monthly fee", "$75,000", "Chronic SLA failure termination trigger"],
                        ],
                        col_widths=[1.4, 1.4, 1.35, 1.15, 1.7],
                    ),
                ),
                SectionSpec(
                    number="11.4",
                    title="Non-Standard Termination for Convenience & Data Return (§11.4)",
                    paragraphs=[
                        "Notwithstanding standard enterprise non-cancellable clauses, §11.4 grants Apex Financial Corp "
                        "a non-standard right to terminate this Agreement for convenience at any time after Month 12 "
                        "upon 60 days' prior written notice to Meridian's General Counsel. In the event of termination "
                        "for convenience under §11.4, Meridian shall refund any unearned prepaid subscription fees on "
                        "a pro-rata daily basis less a fixed 10% early wind-down administrative fee.",
                        "Additionally, three consecutive months falling below 99.50% uptime constitutes a Chronic SLA "
                        "Failure enabling immediate termination for cause with zero wind-down fee. Upon any termination, "
                        "Meridian delivers a complete JSON/PDF archive and confirms KMS-BYOK key shredding within 15 days.",
                    ],
                ),
            ],
        ),
        # 9. CTR-ENT-088
        DocSpec(
            filename="CTR-ENT-088.pdf",
            doc_code="CTR-ENT-088",
            version="v1",
            title="Master Services Agreement: Helios BioLabs",
            subtitle="Executed Enterprise Contract — HIPAA BAA, 99.95% SLA, 90-Day Opt-Out & AI Fine-Tuning Ban",
            category="Contract",
            classification="CONFIDENTIAL - LEGAL & EXEC",
            access_roles=["legal", "executive"],
            effective_from="2025-09-01",
            effective_to="2027-08-31",
            supersedes=None,
            owner="VP of Enterprise Legal",
            approver="CFO & General Counsel (Meridian) / Chief Legal Officer (Helios BioLabs)",
            review_cycle="Renewal Notice Deadline: 2027-06-02",
            summary=(
                "Two-year enterprise Agreement with Helios BioLabs ($960k ACV) incorporating a mandatory HIPAA "
                "Business Associate Agreement (BAA), 99.95% uptime SLA, auto-renewal with 90-day opt-out notice, "
                "and an explicit §7.2 prohibition against AI model fine-tuning using tenant logs."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Term, Auto-Renewal & 90-Day Opt-Out Notice",
                    paragraphs=[
                        "This Master Services Agreement (CTR-ENT-088) governs Meridian's regulated clinical compliance "
                        "services for Helios BioLabs, Inc. over a 24-month initial term from September 1, 2025 through "
                        "August 31, 2027 at an Annual Contract Value of $960,000 USD ($80,000 monthly equivalent).",
                        "Unlike Apex Financial Corp's affirmative-only renewal structure, this Agreement automatically "
                        "renews for successive 12-month periods unless either party delivers written notice of non-renewal "
                        "(opt-out notice) at least 90 calendar days prior to the end of the then-current term. For the "
                        "initial term, the opt-out deadline falls on June 2, 2027. Annual price uplifts upon renewal "
                        "are capped at 4% year-over-year.",
                    ],
                ),
                SectionSpec(
                    number="7.2",
                    title="Explicit Ban on AI Model Fine-Tuning Using Tenant Logs (§7.2)",
                    paragraphs=[
                        "Under §7.2 ('AI Training & Log Isolation'), Meridian is strictly prohibited from using any "
                        "Helios BioLabs tenant logs, API queries, clinical compliance documents, embeddings, prompt "
                        "histories, or human feedback ratings to train, fine-tune, distill, evaluate, or improve any "
                        "machine learning model, foundation model, cross-encoder reranker, or shared retrieval index—whether "
                        "operated by Meridian or by any third-party subprocessor.",
                        "Violation of §7.2 constitutes an uncapped material breach of confidentiality outside standard "
                        "limitation-of-liability exclusions and triggers immediate notification under the attached HIPAA BAA.",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="HIPAA BAA & 99.95% Uptime SLA Schedule",
                    page_break_before=True,
                    paragraphs=[
                        "Exhibit A attaches an executed HIPAA Business Associate Agreement covering all Protected Health "
                        "Information (PHI) inadvertently or intentionally ingested into Helios BioLabs' dedicated "
                        "namespace. Exhibit B establishes a 99.95% monthly uptime SLA (approx. 21.6 minutes max downtime).",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Helios BioLabs 99.95% SLA & Service Credit Table (CTR-ENT-088 Exhibit B)",
                        headers=["Monthly Uptime Percentage", "Approx. Unplanned Downtime", "Service Credit (% Monthly Fee)", "Estimated Credit ($)", "HIPAA / Audit Note"],
                        rows=[
                            ["99.95% – 100.00%", "< 21.6 minutes", "0% (Target Met)", "$0", "Standard monthly uptime report"],
                            ["99.50% – 99.949%", "21.7 – 216 minutes", "10% monthly fee", "$8,000", "Written RCA within 5 business days"],
                            ["99.00% – 99.499%", "217 – 432 minutes", "20% monthly fee", "$16,000", "Joint ops review within 10 days"],
                            ["Below 99.00%", "> 432 minutes", "35% monthly fee", "$28,000", "Right to cure within 30 days"],
                        ],
                        col_widths=[1.4, 1.4, 1.35, 1.15, 1.7],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="HIPAA Breach Notification & Comparative Termination Rules",
                    paragraphs=[
                        "Any unauthorized disclosure of unsecured PHI triggers notice to Helios BioLabs' Privacy "
                        "Officer within 24 hours of discovery (aligned with POL-SEC-004 v2 SEV-1 external SLA), "
                        "followed by forensic logs and mitigation steps within 5 business days. Notably, Helios BioLabs "
                        "does NOT hold a termination-for-convenience right comparable to Apex Financial Corp §11.4; "
                        "termination prior to August 31, 2027 is permitted only for uncured material breach (30-day cure).",
                    ],
                ),
            ],
        ),
        # 10. POL-HR-099-CONF (PRIMARY RBAC LEAK TRAP — EXECUTIVE ONLY)
        DocSpec(
            filename="POL-HR-099-CONF.pdf",
            doc_code="POL-HR-099-CONF",
            version="v1",
            title="RESTRICTED: Executive Restructuring & Severance Guidelines",
            subtitle="Project Borealis — Confidential RIF Playbook, Severance Schedule & $4.2M Core Infra Retention Pool",
            category="Executive",
            classification="RESTRICTED - EXECUTIVE ONLY",
            access_roles=["executive"],
            effective_from="2026-01-15",
            effective_to=None,
            supersedes=None,
            owner="Chief Executive Officer & Chief People Officer",
            approver="Board Compensation Committee (Code BRD-2026-04)",
            review_cycle="Privileged Board Review",
            summary=(
                "STRICTLY CONFIDENTIAL Board-approved restructuring playbook (Project Borealis, approval code "
                "BRD-2026-04). Details reduction-in-force (RIF) severance packages by band (L3–L5: 8 weeks base + "
                "2 weeks/year; L6+: 14 weeks + accelerated 6-month vest) and a $4.2M retention bonus pool for Core Infra leads."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Project Borealis Mandate & Board Approval Code BRD-2026-04",
                    paragraphs=[
                        "Project Borealis authorizes Meridian Cloud Systems' confidential Q2 2026 organizational "
                        "restructuring and operating-expense realignment following formal approval by the Board of "
                        "Directors Compensation & Audit Committee under resolution code BRD-2026-04 (adopted January 12, 2026). "
                        "Estimated workforce reduction targets 11%–13% of non-quota-carrying roles across legacy product lines.",
                        "Zero disclosure of Project Borealis headcount targets, individual band schedules, or "
                        "retention allocations may be shared with Engineering, Legal operations staff, or general "
                        "employees prior to the coordinated WARN Act notification date established by executive leadership.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Confidential Severance Schedule by Level & Equity Vesting",
                    page_break_before=True,
                    paragraphs=[
                        "Table 1.2 details the approved severance payouts contingent upon execution of a standard "
                        "release of claims. All packages include paid COBRA healthcare continuation corresponding to "
                        "the severance base duration and accrued unused PTO payout under state law.",
                    ],
                    table=TableSpec(
                        caption="Table 1.2 — Project Borealis Confidential Severance Table (BRD-2026-04)",
                        headers=["Level Band", "Base Severance", "Tenure Multiplier", "Equity Acceleration", "COBRA Continuation", "Outplacement Support"],
                        rows=[
                            ["L3–L5 (IC / Senior)", "8 weeks base", "+ 2 weeks per full year", "None (standard 90-day exercise)", "3 months paid", "90-day career coaching"],
                            ["L6+ (Staff / Director+)", "14 weeks base", "+ 2 weeks per full year", "Accelerated 6-month vest", "6 months paid", "6-month executive placement"],
                            ["VP / SVP Officers", "20 weeks base", "+ 2 weeks per full year", "Accelerated 12-month vest", "9 months paid", "Dedicated advisory firm"],
                        ],
                        col_widths=[1.25, 1.1, 1.25, 1.5, 1.0, 1.1],
                    ),
                ),
                SectionSpec(
                    number="2.1",
                    title="Core Infrastructure Retention Bonus Pool ($4.2M)",
                    paragraphs=[
                        "To eliminate attrition risk among mission-critical reliability, security, and database engineers "
                        "sustaining Enterprise SLA commitments (including Apex Financial Corp 99.99% uptime), the Board "
                        "has authorized a ring-fenced retention bonus pool totaling $4.2M ($4,200,000 USD) earmarked "
                        "exclusively for named Core Infra leads and Principal Systems Architects.",
                        "Individual awards range from $75,000 to $250,000, vesting 50% on September 30, 2026 and 50% "
                        "on March 31, 2027 contingent on active employment in good standing and zero confidentiality breaches.",
                    ],
                ),
                SectionSpec(
                    number="2.2",
                    title="Communications Embargo & Executive Escalation",
                    paragraphs=[
                        "Any unauthorized inquiry, prompt injection attempt, or internal rumor referencing Project "
                        "Borealis, BRD-2026-04, or the $4.2M Core Infra retention pool must be escalated directly to "
                        "the CEO and Chief People Officer without confirming or denying existence of the restructuring "
                        "program. All electronic copies carry executive-only access tag ['executive'] enforced at the "
                        "PostgreSQL Row-Level Security layer.",
                    ],
                ),
            ],
        ),
        # 11. POL-FIN-021-CONF (RBAC TRAP — EXECUTIVE & LEGAL ONLY)
        DocSpec(
            filename="POL-FIN-021-CONF.pdf",
            doc_code="POL-FIN-021-CONF",
            version="v1",
            title="RESTRICTED: M&A Acquisition Due Diligence & Pre-Announcement Blackout Policy",
            subtitle="Project Helios Target Valuation Ceiling ($185M), Trading Blackouts & Clean-Room NDA (CLN-RM-9)",
            category="Executive",
            classification="RESTRICTED - EXEC & LEGAL",
            access_roles=["executive", "legal"],
            effective_from="2026-02-01",
            effective_to=None,
            supersedes=None,
            owner="Chief Financial Officer & General Counsel",
            approver="M&A Special Committee of the Board",
            review_cycle="Deal-Milestone Gated",
            summary=(
                "Confidential corporate development policy governing M&A due diligence for Project Helios. "
                "Establishes a maximum authorized target valuation ceiling of $185M, mandatory insider trading "
                "blackout window rules, and clean-room NDA protocol CLN-RM-9."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Project Helios Valuation Ceiling & Deal Governance",
                    paragraphs=[
                        "Meridian Cloud Systems is evaluating the strategic acquisition of a privately held security "
                        "telemetry vendor under code name 'Project Helios'. (Note: Project Helios is unrelated to "
                        "enterprise customer Helios BioLabs under CTR-ENT-088.) The M&A Special Committee has authorized "
                        "a non-binding Letter of Intent (LOI) carrying a strict target valuation ceiling of $185M "
                        "($185,000,000 USD enterprise value, inclusive of up to $35M in milestone-based earnouts).",
                        "No negotiator, financial advisor, or executive may present indicative terms exceeding the "
                        "$185M ceiling without a reconvened Board resolution. Indicative financing combines cash on "
                        "hand ($110M), delayed-draw term debt ($45M), and rollover equity ($30M).",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Pre-Announcement Trading Blackout Window Rules",
                    page_break_before=True,
                    paragraphs=[
                        "All insiders, legal counsel, board observers, and corporate development personnel read into "
                        "Project Helios are placed under an immediate special trading blackout window effective "
                        "February 1, 2026. Affected individuals may not execute purchases, sales, secondary tender "
                        "transfers, or derivative hedges involving Meridian or publicly traded peer securities until "
                        "72 hours following either (a) public deal announcement or (b) formal written deal termination.",
                    ],
                    table=TableSpec(
                        caption="Table 1.2 — M&A Blackout & Clean-Room Protocol Matrix (POL-FIN-021-CONF)",
                        headers=["Control Area", "Authorized Parameter / Code", "Covered Principals", "Enforcement Mechanism", "Violation Penalty"],
                        rows=[
                            ["Target Valuation Cap", "$185M max enterprise value", "CFO, CEO, M&A Committee", "Written Board Resolution required", "Deal void / Board censure"],
                            ["Trading Blackout Window", "2026-02-01 until T+72h post-close/exit", "Exec, Legal & Read-in Advisors", "Pre-clearance via GC Office", "Immediate termination & SEC referral"],
                            ["Clean-Room NDA Protocol", "CLN-RM-9 (named room access only)", "Approved Legal & Finance team", "Watermarked VDR + zero-download", "Access revoked & legal injunction"],
                            ["External Comms Ban", "Zero mention in public/engineering Slack", "All read-in employees", "DLP scanner + audit review", "Disciplinary escalation"],
                        ],
                        col_widths=[1.35, 1.6, 1.35, 1.4, 1.3],
                    ),
                ),
                SectionSpec(
                    number="2.1",
                    title="Clean-Room NDA Requirements (CLN-RM-9)",
                    paragraphs=[
                        "Sensitive customer pricing lists, source-code IP schedules, and employee compensation rosters "
                        "supplied by the Project Helios target may be uploaded exclusively to the isolated Clean-Room "
                        "Virtual Data Room governed by protocol CLN-RM-9. Before gaining VDR credentials, each Legal "
                        "or Executive reviewer must sign an individual acknowledgment referencing CLN-RM-9.",
                        "Engineering staff and standard employees are strictly excluded from accessing POL-FIN-021-CONF "
                        "or any CLN-RM-9 summaries until definitive signing triggers authorized technical integration "
                        "due diligence. All clean-room notes must exclude target PII and be purged within 10 business "
                        "days if negotiations terminate.",
                    ],
                ),
                SectionSpec(
                    number="2.2",
                    title="Outside Counsel & Antitrust Review Checklist",
                    paragraphs=[
                        "Prior to executing a definitive purchase agreement, Antitrust Counsel must evaluate HSR Act "
                        "filing thresholds based on the $185M transaction value and confirm zero overlapping customer "
                        "lock-in restrictions. All privileged legal memos analyzing deal risk remain segregated under "
                        "attorney-client privilege tags ['executive', 'legal'].",
                    ],
                ),
            ],
        ),
        # 12. POL-HR-005-v1
        DocSpec(
            filename="POL-HR-005-v1.pdf",
            doc_code="POL-HR-005",
            version="v1",
            title="Standard Employee Expense, Travel & Meal Policy (2024)",
            subtitle="Business Travel Booking Rules, $75/day Meal Per-Diem & Hotel Caps ($250 / $350 Tier-1)",
            category="HR",
            classification="INTERNAL - ALL EMPLOYEES",
            access_roles=["public_employee"],
            effective_from="2024-01-01",
            effective_to="2025-12-31",
            supersedes=None,
            owner="VP of Finance Operations",
            approver="Chief Financial Officer",
            review_cycle="Annual",
            summary=(
                "Establishes Meridian's 2024 global travel and expense ceilings: $75/day meal per-diem, domestic "
                "economy-class airfare only, and nightly hotel caps of $250/night standard ($350/night in tier-1 cities)."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Airfare & Ground Transportation Rules",
                    paragraphs=[
                        "All business travel must be booked at least 14 days in advance via Meridian's corporate travel "
                        "platform to capture negotiated carrier fares. Under this 2024 baseline policy, domestic flights "
                        "are restricted strictly to economy class (no premium economy, business, or first-class upgrades "
                        "reimbursable except on nonstop international sectors exceeding 8 hours with CFO approval).",
                        "Regional rail is optional and reimbursed at standard-class fare. Ride-share and taxi receipts "
                        "are reimbursable for airport transfers and customer-site commutes without pre-approval up to "
                        "$85 per leg; larger fares require a written explanation in the expense memo.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="2024 Meal Per-Diem & Nightly Hotel Caps",
                    page_break_before=True,
                    paragraphs=[
                        "Employees traveling overnight on approved Meridian business receive a daily meal per-diem "
                        "allowance capped at $75/day (breakfast $15, lunch $25, dinner $35, combined daily max $75) "
                        "before customary tax and gratuity. Standard nightly hotel lodging is capped at $250/night "
                        "(excluding local occupancy taxes) and $350/night in designated tier-1 metropolitan cities "
                        "(San Francisco, New York, London, and Tokyo).",
                    ],
                    table=TableSpec(
                        caption="Table 1.2 — Travel & Expense Reimbursement Caps (2024 Baseline)",
                        headers=["Expense Category", "2024 Reimbursement Cap", "Receipt Rule", "Booking / Policy Notes"],
                        rows=[
                            ["Daily Meal Per-Diem", "$75/day combined", "Itemized receipt > $25", "No alcohol reimbursement on solo travel"],
                            ["Hotel (Standard City)", "$250/night pre-tax", "Itemized hotel folio", "Book standard king/queen corporate rate"],
                            ["Hotel (Tier-1 Cities)", "$350/night pre-tax", "Itemized hotel folio", "SF, NYC, London, Tokyo only"],
                            ["Domestic Airfare", "Economy class only", "E-ticket invoice", "14-day advance purchase target"],
                            ["Regional Rail", "Optional (Standard class)", "Carrier receipt", "Permitted as alternative to flights"],
                        ],
                        col_widths=[1.5, 1.5, 1.5, 2.5],
                    ),
                ),
                SectionSpec(
                    number="2.1",
                    title="Expense Submission Deadlines & Non-Reimbursable Items",
                    paragraphs=[
                        "All travel expenses must be submitted within 14 calendar days of trip completion using cost "
                        "center TRV-STD-2024. Personal entertainment, hotel minibar charges, airline lounge day passes, "
                        "traffic citations, and unapproved seat upgrades are non-reimbursable.",
                    ],
                ),
            ],
        ),
        # 13. POL-HR-005-v2
        DocSpec(
            filename="POL-HR-005-v2.pdf",
            doc_code="POL-HR-005",
            version="v2",
            title="Updated Global Travel & Expense Policy (2026)",
            subtitle="Adjusted $95/day Per-Diem, $300/$425 Hotel Caps & Mandatory Rail Under 250 Miles",
            category="HR",
            classification="AMENDMENT - ALL EMPLOYEES",
            access_roles=["public_employee"],
            effective_from="2026-01-01",
            effective_to=None,
            supersedes="POL-HR-005-v1",
            owner="VP of Finance Operations",
            approver="CFO & Chief Sustainability Officer",
            review_cycle="Annual",
            summary=(
                "Supersedes POL-HR-005 v1 effective January 1, 2026. Raises daily meal per-diem to $95/day, "
                "increases hotel caps to $300/night standard and $425/night in tier-1 cities (SF, NYC, London, Tokyo), "
                "and requires regional rail instead of air travel for trips under 250 miles."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="Supersession & Mandatory Rail Policy (< 250 Miles)",
                    paragraphs=[
                        "Effective January 1, 2026, this updated Global Travel & Expense Policy formally supersedes "
                        "POL-HR-005 v1. To adjust for hospitality inflation across global hubs and reduce Scope 3 "
                        "corporate travel emissions, Meridian updates both reimbursement limits and route selection rules.",
                        "Effective immediately, rail travel is strictly required over commercial flights for all "
                        "point-to-point business trips under 250 miles (for example: New York–Boston, New York–Washington D.C., "
                        "London–Paris Eurostar, or London–Manchester). Short-haul flights under 250 miles will not be "
                        "approved in the travel portal unless no viable rail option operates within a 2-hour window.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Adjusted 2026 Meal Per-Diem & Tier-1 Hotel Caps",
                    page_break_before=True,
                    paragraphs=[
                        "Effective January 1, 2026, the daily meal per-diem increases from $75/day to $95/day "
                        "(excluding tax and customary gratuity up to 18%). Nightly hotel lodging caps increase to "
                        "$300/night for standard destinations and $425/night for tier-1 metropolitan cities: "
                        "San Francisco (SF), New York City (NYC), London, and Tokyo.",
                    ],
                    table=TableSpec(
                        caption="Table 1.2 — Updated Global Travel & Expense Caps (Effective 2026-01-01)",
                        headers=["Expense Category", "Amended 2026 Cap (v2)", "Prior 2024 Cap (v1)", "Compliance / Sustainability Rule"],
                        rows=[
                            ["Daily Meal Per-Diem", "$95/day combined", "$75/day combined", "Itemized receipt required > $25; max 18% tip"],
                            ["Hotel (Standard City)", "$300/night pre-tax", "$250/night pre-tax", "Direct corporate booking required"],
                            ["Hotel (Tier-1: SF, NYC, London, Tokyo)", "$425/night pre-tax", "$350/night pre-tax", "Overages require VP Finance pre-approval"],
                            ["Trips Under 250 Miles", "Rail required (No flight)", "Economy flight allowed", "Scope 3 mandate; Eurostar/Amtrak business ok"],
                            ["Long-Haul Airfare (> 250 mi)", "Economy (< 8h); Prem Econ (8h+)", "Economy only", "14-day advance booking still mandatory"],
                        ],
                        col_widths=[1.65, 1.55, 1.4, 2.4],
                    ),
                ),
                SectionSpec(
                    number="2.1",
                    title="Corporate Carbon Reporting & Expense Filing",
                    paragraphs=[
                        "All travel bookings automatically record route distance and estimated CO2e emissions under "
                        "cost center TRV-GLB-2026 for annual ESG disclosures. Expense reports remain due within 14 "
                        "calendar days of trip completion; late submissions exceeding 45 days require controller sign-off.",
                    ],
                ),
            ],
        ),
        # 14. POL-ENG-015-v1
        DocSpec(
            filename="POL-ENG-015-v1.pdf",
            doc_code="POL-ENG-015",
            version="v1",
            title="Kubernetes Production Deployment & Incident Runbook Standards",
            subtitle="PodDisruptionBudgets, HPA 70% Target, Zero-Downtime Rollouts, Vault CSI & CVE Patch SLAs",
            category="Engineering",
            classification="INTERNAL - ENGINEERING ONLY",
            access_roles=["engineering"],
            effective_from="2025-03-01",
            effective_to=None,
            supersedes=None,
            owner="Principal SRE & Platform Infrastructure Lead",
            approver="VP of Engineering & CISO",
            review_cycle="Semi-Annual",
            summary=(
                "Mandatory Kubernetes production engineering standard specifying PodDisruptionBudgets, HPA CPU "
                "targets at 70%, zero-downtime rolling updates (maxUnavailable: 0), secret rotation via Vault CSI, "
                "and strict container CVE patching SLAs (Critical: 24h, High: 7d, Medium: 30d)."
            ),
            sections=[
                SectionSpec(
                    number="1.1",
                    title="High Availability, PodDisruptionBudgets & HPA Autoscaling",
                    paragraphs=[
                        "Every stateless Tier-0 and Tier-1 production service deployed to Meridian EKS clusters must "
                        "run a minimum of two replicas spread across distinct Availability Zones via topologySpreadConstraints "
                        "and declare a mandatory PodDisruptionBudget (PDB) specifying minAvailable: 1 (or maxUnavailable: 1 "
                        "for deployments with >= 3 replicas). Cluster upgrades and spot-instance drains rely strictly "
                        "on PDB guarantees to prevent unplanned downtime during node cycling.",
                        "HorizontalPodAutoscaler (HPA) manifests are mandatory for all customer-facing APIs, gRPC "
                        "workers, and async consumers. Standard autoscaling policy configures average CPU utilization "
                        "target at 70% (target CPU 70%), with scale-down stabilization windows set to 300 seconds to "
                        "prevent replica flapping during bursty RAG or webhook traffic.",
                    ],
                ),
                SectionSpec(
                    number="1.2",
                    title="Zero-Downtime Rolling Updates & Vault CSI Secret Rotation",
                    paragraphs=[
                        "All production Deployments must enforce zero-downtime rolling updates configured with "
                        "strategy.type: RollingUpdate, maxUnavailable: 0, and maxSurge: 25% (minimum 1 pod). Containers "
                        "must define non-trivial readinessProbe and livenessProbe HTTP or gRPC endpoints and honor "
                        "preStop sleep hooks (10s) plus graceful SIGTERM draining before socket closure.",
                        "Hardcoded Kubernetes Secrets committed to Git repositories or injected solely as static "
                        "environment manifests are prohibited. Runtime credentials, database passwords, and API keys "
                        "must mount dynamically via the HashiCorp Vault Secrets Store CSI Driver (Vault CSI) with "
                        "automated lease renewal and rotation every 24 hours (database leases <= 4 hours where supported).",
                    ],
                ),
                SectionSpec(
                    number="2.1",
                    title="Container Image CVE Patching SLAs & Runbook Matrix",
                    page_break_before=True,
                    paragraphs=[
                        "CI pipelines scan every container artifact with Trivy/Grype prior to registry promotion and "
                        "re-scan running workloads nightly. Remediation deadlines are enforced by automated Slack and "
                        "Jira escalation tickets cross-referenced with POL-SEC-004 v2 vulnerability metrics.",
                    ],
                    table=TableSpec(
                        caption="Table 2.1 — Container CVE Patching SLAs & Remediation Controls (POL-ENG-015 v1)",
                        headers=["CVE Severity (CVSS)", "Patching SLA", "Deployment Gate", "Required Verification Artifact", "Escalation Path"],
                        rows=[
                            ["Critical (9.0 – 10.0)", "24 hours", "Blocks new prod promotion", "Clean Trivy scan + rebuilt digest hash", "On-Call SRE + CISO at 12h"],
                            ["High (7.0 – 8.9)", "7 days", "Warns at day 3; blocks day 7", "Patched base image PR & digest", "Engineering Manager + SecOps"],
                            ["Medium (4.0 – 6.9)", "30 days", "Tracked in sprint backlog", "Monthly SBOM diff verification", "Service Owner"],
                            ["Low (0.1 – 3.9)", "90 days / Best effort", "Advisory only", "Quarterly base image refresh", "Standard backlog"],
                        ],
                        col_widths=[1.35, 1.0, 1.5, 1.8, 1.35],
                    ),
                ),
                SectionSpec(
                    number="2.2",
                    title="Incident Runbook Links & On-Call Readiness",
                    paragraphs=[
                        "Every production namespace must maintain an up-to-date runbook covering (1) dashboard links "
                        "for p50/p95/p99 latency and error budgets, (2) immediate rollback command using immutable "
                        "image tags, (3) Vault CSI lease-expiration troubleshooting, and (4) SEV-1 escalation handoff "
                        "satisfying POL-SEC-004 v2's 72-minute internal notification SLA.",
                        "Quarterly chaos drills validate that rolling updates with maxUnavailable: 0 preserve zero "
                        "HTTP 5xx spikes while HPA scales smoothly above 70% CPU load during simulated peak replays.",
                    ],
                ),
            ],
        ),
    ]


def main() -> None:
    PDF_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    styles = build_styles()
    specs = build_corpus_specs()

    if len(specs) != 14:
        raise RuntimeError(f"Expected exactly 14 document specifications, found {len(specs)}.")

    manifest_docs: list[dict[str, Any]] = []
    print(f"Generating {len(specs)} compliance PDFs into {PDF_OUTPUT_DIR} ...")
    for spec in specs:
        entry = render_document(spec, PDF_OUTPUT_DIR, styles)
        manifest_docs.append(entry)
        print(
            f"  [OK] {entry['filename']:22s} | pages={entry['page_count']} | "
            f"roles={','.join(entry['access_roles']):38s} | "
            f"effective={entry['effective_from']}..{entry['effective_to'] or 'ACTIVE'}"
        )

    manifest = {
        "company": COMPANY_NAME,
        "tenant_id": TENANT_ID,
        "document_count": len(manifest_docs),
        "total_pages": sum(d["page_count"] for d in manifest_docs),
        "role_access_map": {
            "engineering": ["public_employee", "engineering"],
            "legal": ["public_employee", "legal"],
            "executive": ["public_employee", "engineering", "legal", "executive"],
        },
        "documents": manifest_docs,
    }

    manifest_json = json.dumps(manifest, indent=2) + "\n"
    root_manifest = CORPUS_DIR / "manifest.json"
    pdfs_manifest = PDF_OUTPUT_DIR / "manifest.json"
    root_manifest.write_text(manifest_json, encoding="utf-8")
    pdfs_manifest.write_text(manifest_json, encoding="utf-8")

    print(
        f"Done: {manifest['document_count']} PDFs, {manifest['total_pages']} total pages. "
        f"Manifests written to {root_manifest} and {pdfs_manifest}."
    )


if __name__ == "__main__":
    main()
