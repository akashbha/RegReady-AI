"""Pure native PyMuPDF Readiness PDF renderer (HTML-free, watermarked on every page)."""

from __future__ import annotations

import hashlib
import logging
import os
from datetime import UTC
from pathlib import Path

import pymupdf
from pydantic import BaseModel

from app.modules.readiness_pack import (
    SYNTHETIC_WATERMARK_TEXT,
    PackType,
    StructuredDecisionPack,
    assert_no_prohibited_claims,
)
from app.modules.regulatory_ledger import RequirementApplicability

logger = logging.getLogger(__name__)

_FOREST_RGB = (0.090, 0.255, 0.204)  # #174134
_IVORY_RGB = (0.969, 0.965, 0.945)   # #F7F6F1
_SAGE_RGB = (0.929, 0.949, 0.933)    # #EDF2EE
_BORDER_RGB = (0.847, 0.875, 0.855)  # #D8DFDA
_INK_RGB = (0.090, 0.129, 0.114)     # #17211D
_MUTED_RGB = (0.322, 0.380, 0.353)   # #52615A
_RED_RGB = (0.600, 0.149, 0.149)     # #992626
_RED_TINT = (0.988, 0.933, 0.933)    # #FCEEEE
_WM_LIGHT_RED = (0.91, 0.78, 0.78)   # Subtle readable diagonal watermark

_UNICODE_FONT_CANDIDATES = [
    r"C:\Windows\Fonts\Nirmala.ttc",
    r"C:\Windows\Fonts\segoeui.ttf",
    r"C:\Windows\Fonts\arial.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
]

_LOCALIZED_HEADERS: dict[str, dict[str, str]] = {
    "en-IN": {
        PackType.READINESS_REPORT.value: "Synthetic Regulatory Readiness Assessment Report",
        PackType.MOCK_APPLICATION.value: "Watermarked Mock Application Draft (Non-Official)",
        PackType.ESCALATION_DOSSIER.value: "Structured Human Escalation Summary",
    },
    "hi-IN": {
        PackType.READINESS_REPORT.value: "कृत्रिम नियामक तैयारी मूल्यांकन रिपोर्ट (Synthetic Readiness)",
        PackType.MOCK_APPLICATION.value: "वॉटरमार्क मॉक आवेदन प्रारूप (अनाधिकारिक Mock Draft)",
        PackType.ESCALATION_DOSSIER.value: "संरचित मानव एस्केलेशन सारांश (Escalation Summary)",
    },
    "kn-IN": {
        PackType.READINESS_REPORT.value: "ಕೃತಕ ನಿಯಂತ್ರಕ ಸಿದ್ಧತೆ ಮೌಲ್ಯಮಾಪನ ವರದಿ (Synthetic Readiness)",
        PackType.MOCK_APPLICATION.value: "ವಾಟರ್‌ಮಾರ್ಕ್ ಮಾಡಿದ ಮಾಕ್ ಅರ್ಜಿ ಕರಡು (Mock Draft)",
        PackType.ESCALATION_DOSSIER.value: "ರಚನಾತ್ಮಕ ಮಾನವ ಎಸ್ಕಲೇಷನ್ ಸಾರಾಂಶ (Escalation)",
    },
}


class RenderedPdfResult(BaseModel):
    """Rendered PDF bytes, exact SHA-256 content hash, and structural verification metrics."""

    pdf_bytes: bytes
    sha256_hash: str
    size_bytes: int
    page_count: int
    filename: str
    language_code: str
    extracted_text_preview: str


def _resolve_unicode_font() -> str | None:
    for cand in _UNICODE_FONT_CANDIDATES:
        if os.path.isfile(cand) and Path(cand).suffix.lower() in {".ttf", ".ttc", ".otf"}:
            return cand
    return None


def _pack_filename(pack: StructuredDecisionPack, case_code: str) -> str:
    kind = {
        PackType.MOCK_APPLICATION: "mock-application-draft",
        PackType.ESCALATION_DOSSIER: "human-escalation-summary",
        PackType.READINESS_REPORT: "readiness-assessment",
    }[pack.pack_type]
    suffix = "-INVALIDATED" if pack.status == "invalidated" else ""
    safe_code = "".join(ch for ch in case_code if ch.isalnum() or ch in {"-", "_"}) or "CASE"
    return f"RegReady-{safe_code}-{kind}-v{pack.version_no}-rev{pack.case_revision}{suffix}.pdf"


class ReadinessPdfRenderer:
    """Renders text-selectable watermarked PDF reports directly from StructuredDecisionPack."""

    PAGE_W = 595.0  # A4 points
    PAGE_H = 842.0
    MARGIN_X = 42.0
    CONTENT_W = 595.0 - 84.0
    HEADER_H = 68.0
    FOOTER_Y = 804.0
    MAX_BODY_Y = 776.0

    @classmethod
    def render(
        cls,
        *,
        pack: StructuredDecisionPack,
        case_code: str,
        business_name: str,
        language_code: str = "en-IN",
    ) -> RenderedPdfResult:
        """Render a multi-page, text-selectable PDF stamped on every page."""
        assert_no_prohibited_claims(pack.recommended_next_action)
        for reason in pack.conditional_or_unmet_reasons:
            assert_no_prohibited_claims(reason)

        watermark = pack.synthetic_watermark or SYNTHETIC_WATERMARK_TEXT
        unicode_font_path = _resolve_unicode_font()

        doc = pymupdf.open()
        cursor_y = cls.HEADER_H + 14.0

        def _setup_font(page: pymupdf.Page) -> tuple[str, str]:
            if unicode_font_path and language_code in {"hi-IN", "kn-IN"}:
                try:
                    page.insert_font(fontname="reg_uni", fontfile=unicode_font_path)
                except Exception as exc:
                    logger.debug("Optional unicode font insertion skipped: %s", exc)
            return "helv", "hebo"

        def _new_page() -> tuple[pymupdf.Page, str, str]:
            page = doc.new_page(width=cls.PAGE_W, height=cls.PAGE_H)
            body_font, bold_font = _setup_font(page)

            # Diagonal subtle synthetic watermark layer behind body
            wm_rect = pymupdf.Rect(50, 320, cls.PAGE_W - 50, 520)
            page.insert_textbox(
                wm_rect,
                f"{watermark}\n{watermark}",
                fontsize=18,
                fontname=bold_font,
                color=_WM_LIGHT_RED,
                align=pymupdf.TEXT_ALIGN_CENTER,
            )

            # Top forest-green identity + red synthetic warning strip
            top_bar = pymupdf.Rect(0, 0, cls.PAGE_W, 38)
            page.draw_rect(top_bar, fill=_FOREST_RGB, color=_FOREST_RGB)
            page.insert_text(
                (cls.MARGIN_X, 24),
                f"RegReady AI | {case_code} | rev {pack.case_revision} | {pack.pack_version_label}",
                fontsize=10.5,
                fontname=bold_font,
                color=(1, 1, 1),
            )
            wm_bar = pymupdf.Rect(cls.MARGIN_X, 42, cls.PAGE_W - cls.MARGIN_X, 62)
            page.draw_rect(wm_bar, fill=_RED_TINT, color=_RED_RGB, width=0.8)
            page.insert_textbox(
                pymupdf.Rect(cls.MARGIN_X + 6, 46, cls.PAGE_W - cls.MARGIN_X - 6, 61),
                watermark,
                fontsize=8.5,
                fontname=bold_font,
                color=_RED_RGB,
                align=pymupdf.TEXT_ALIGN_CENTER,
            )
            return page, body_font, bold_font

        page, body_font, bold_font = _new_page()

        def _ensure_space(needed: float) -> None:
            nonlocal page, body_font, bold_font, cursor_y
            if cursor_y + needed > cls.MAX_BODY_Y:
                page, body_font, bold_font = _new_page()
                cursor_y = cls.HEADER_H + 14.0

        def _write_heading(text: str) -> None:
            nonlocal cursor_y
            _ensure_space(28.0)
            cursor_y += 6.0
            box = pymupdf.Rect(cls.MARGIN_X, cursor_y, cls.PAGE_W - cls.MARGIN_X, cursor_y + 20)
            page.draw_rect(box, fill=_SAGE_RGB, color=_BORDER_RGB, width=0.6)
            page.insert_text(
                (cls.MARGIN_X + 8, cursor_y + 13.5),
                text,
                fontsize=10,
                fontname=bold_font,
                color=_FOREST_RGB,
            )
            cursor_y += 26.0

        def _write_lines(
            lines: list[str],
            *,
            font_size: float = 9.0,
            bold: bool = False,
            use_unicode: bool = False,
        ) -> None:
            nonlocal cursor_y
            fname = "reg_uni" if (use_unicode and unicode_font_path) else (
                bold_font if bold else body_font
            )
            line_h = font_size * 1.45
            for raw in lines:
                wrapped = _wrap_text(raw, max_chars=92 if font_size <= 9.2 else 78)
                _ensure_space(len(wrapped) * line_h + 6.0)
                for seg in wrapped:
                    page.insert_text(
                        (cls.MARGIN_X + 4, cursor_y + font_size),
                        seg,
                        fontsize=font_size,
                        fontname=fname,
                        color=_INK_RGB,
                    )
                    cursor_y += line_h
                cursor_y += 2.0

        # Document Title & Package Completeness Banner
        loc_titles = _LOCALIZED_HEADERS.get(language_code, _LOCALIZED_HEADERS["en-IN"])
        en_title = _LOCALIZED_HEADERS["en-IN"][pack.pack_type.value]
        loc_title = loc_titles[pack.pack_type.value]
        if loc_title != en_title and unicode_font_path:
            _write_lines([loc_title], font_size=12.0, bold=True, use_unicode=True)
        _write_lines([en_title], font_size=13.5, bold=True)

        if pack.status == "invalidated":
            _ensure_space(40.0)
            inv_box = pymupdf.Rect(
                cls.MARGIN_X, cursor_y, cls.PAGE_W - cls.MARGIN_X, cursor_y + 34
            )
            page.draw_rect(inv_box, fill=_RED_TINT, color=_RED_RGB, width=1.2)
            _write_lines(
                [
                    "HISTORICAL / INVALIDATED PACK — DO NOT USE AS CURRENT READINESS",
                    f"Invalidated reason: {pack.invalidated_reason or 'Superseded by newer facts'}",
                ],
                font_size=8.8,
                bold=True,
            )
            cursor_y += 6.0

        pkg_kind = (
            "COMPLETE WATERMARKED MOCK PREPARATION PACKAGE (NON-OFFICIAL PROTOTYPE)"
            if pack.is_complete_mock_package and pack.status == "current"
            else "INCOMPLETE READINESS / GUIDANCE REPORT (PENDING ITEMS BELOW)"
        )
        _write_lines(
            [
                f"Package Status: {pkg_kind}",
                f"Outcome Classification: {pack.readiness_outcome.value} | "
                f"Pack Status: {pack.status}",
                f"Business Entity: {business_name} ({case_code}) | Pack ID: {pack.pack_id}",
                f"Journey: {pack.journey_id} ({pack.journey_version}) | "
                f"Ruleset: {pack.ruleset_version or '1.0.0-synthetic'} | "
                f"Case Revision: {pack.case_revision}",
                f"Generated At (UTC): {pack.created_at.astimezone(UTC).isoformat()}",
                f"Notice: {pack.disclaimer}",
            ],
            font_size=8.8,
        )

        # Evaluated Pathway & Next Actions
        _write_heading("1. Evaluated Synthetic Pathway & Permissible Next Actions")
        _write_lines(
            [
                f"Evaluated Pathway: {pack.evaluated_pathway or 'UNRESOLVED'}",
                f"Recommended Next Action: {pack.recommended_next_action}",
                *[f"- Action: {act}" for act in pack.permissible_next_actions],
            ]
        )

        # Confirmed Business Facts
        _write_heading(f"2. Confirmed Business Facts ({len(pack.confirmed_facts)})")
        if not pack.confirmed_facts:
            _write_lines(["No confirmed business facts recorded yet."])
        else:
            fact_lines = [
                f"- {cf.fact_key} = {cf.value} {cf.units or cf.currency or ''} "
                f"[{cf.verification_status}, v{cf.version_no}, ref={cf.source_evidence_ref}]"
                for cf in pack.confirmed_facts
            ]
            _write_lines(fact_lines)

        # Applicable & Inapplicable Regulatory State Ledger
        app_items = [
            it
            for it in pack.requirement_ledger
            if it.applicability != RequirementApplicability.INAPPLICABLE
        ]
        inapp_items = [
            it
            for it in pack.requirement_ledger
            if it.applicability == RequirementApplicability.INAPPLICABLE
        ]
        _write_heading(
            f"3. Applicable / Conditional / Unresolved Requirements ({len(app_items)})"
        )
        if not app_items:
            _write_lines(["No active ledger items."])
        else:
            for it in app_items:
                _write_lines(
                    [
                        f"* {it.requirement_code} — {it.title} | "
                        f"Applicability={it.applicability.value} | "
                        f"Fulfilment={it.fulfilment_status.value}",
                        f"  Source: {it.source_reference} [{it.clause_reference}] | "
                        f"Rule {it.rule_id}@{it.rule_version}",
                        f"  Rationale: {it.rationale}",
                    ],
                    font_size=8.6,
                )

        _write_heading(f"4. Inapplicable Requirements ({len(inapp_items)})")
        if not inapp_items:
            _write_lines(["None excluded."])
        else:
            _write_lines(
                [
                    f"- {it.requirement_code} ({it.title}): {it.rationale} "
                    f"[{it.clause_reference}]"
                    for it in inapp_items
                ],
                font_size=8.6,
            )

        # Missing Info, Missing Documents, Conditional/Unmet Reasons, Contradictions & Deltas
        _write_heading("5. Missing Information, Supporting Documents & Unmet Conditions")
        _write_lines(
            [
                f"Missing Information Fields: {', '.join(pack.missing_information) or 'None'}",
                f"Required / Missing Evidence: {', '.join(pack.missing_evidence) or 'None'}",
                f"Unmet Requirements: {', '.join(pack.unmet_requirements) or 'None'}",
                f"Conflicting Facts / Evidence: {', '.join(pack.conflicting_items) or 'None'}",
                *[f"- Reason: {r}" for r in pack.conditional_or_unmet_reasons],
            ],
            font_size=8.6,
        )

        _write_heading("6. Document Contradictions, Escalations & PathDelta Summary")
        sec6_lines: list[str] = []
        if pack.document_contradiction_summary:
            sec6_lines.extend([f"- Discrepancy: {d}" for d in pack.document_contradiction_summary])
        else:
            sec6_lines.append("Open DocIntel Discrepancies: None recorded.")
        if pack.escalation_reasons:
            sec6_lines.extend([f"- Escalation: {e}" for e in pack.escalation_reasons])
        else:
            sec6_lines.append("Human Escalations: None active.")
        sec6_lines.append(
            f"Latest PathDelta Summary: {pack.delta_summary or 'Initial evaluation.'}"
        )
        _write_lines(sec6_lines, font_size=8.6)

        # Grounded Source Citations & Audit IDs
        _write_heading("7. Source Citations & Immutable Audit Trail")
        cite_lines = [f"- Ref: {sr}" for sr in pack.source_references]
        for sc in pack.cited_sources:
            cite_lines.append(
                f"- Structured Citation: {sc.source_code} v{sc.source_version} "
                f"[{sc.clause_ref}] (source_id={sc.source_id}, clause_id={sc.clause_id or 'n/a'})"
            )
        cite_lines.append(
            f"Audit References: {', '.join(pack.audit_references) or 'recorded-in-case'}"
        )
        _write_lines(cite_lines, font_size=8.5)

        # Stamp consistent watermark + page numbering footer on EVERY page
        total_pages = len(doc)
        for idx, pg in enumerate(doc, start=1):
            _, footer_bold = _setup_font(pg)
            pg.draw_line(
                pymupdf.Point(cls.MARGIN_X, cls.FOOTER_Y - 8),
                pymupdf.Point(cls.PAGE_W - cls.MARGIN_X, cls.FOOTER_Y - 8),
                color=_BORDER_RGB,
                width=0.7,
            )
            status_tag = (
                "HISTORICAL / INVALIDATED" if pack.status == "invalidated" else pack.status.upper()
            )
            pg.insert_text(
                (cls.MARGIN_X, cls.FOOTER_Y + 4),
                f"{watermark} | {status_tag} | Page {idx} of {total_pages}",
                fontsize=8.2,
                fontname=footer_bold,
                color=_RED_RGB if pack.status == "invalidated" else _MUTED_RGB,
            )

        try:
            doc.subset_fonts()
        except Exception as exc:
            logger.debug("Optional font subsetting skipped: %s", exc)
        pdf_bytes = doc.tobytes(garbage=3, deflate=True)
        doc.close()

        sha_hex = hashlib.sha256(pdf_bytes).hexdigest()
        # Verify text extraction cleanly before returning
        verify_doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            all_text = "\n".join(str(p.get_text("text")) for p in verify_doc)
            rendered_pages = len(verify_doc)
        finally:
            verify_doc.close()

        return RenderedPdfResult(
            pdf_bytes=pdf_bytes,
            sha256_hash=sha_hex,
            size_bytes=len(pdf_bytes),
            page_count=rendered_pages,
            filename=_pack_filename(pack, case_code),
            language_code=language_code,
            extracted_text_preview=all_text[:1200],
        )


def _wrap_text(text: str, *, max_chars: int = 90) -> list[str]:
    clean = " ".join(str(text).split())
    if len(clean) <= max_chars:
        return [clean]
    out: list[str] = []
    cur = ""
    for word in clean.split(" "):
        if not cur:
            cur = word
        elif len(cur) + 1 + len(word) <= max_chars:
            cur = f"{cur} {word}"
        else:
            out.append(cur)
            cur = word
    if cur:
        out.append(cur)
    return out
