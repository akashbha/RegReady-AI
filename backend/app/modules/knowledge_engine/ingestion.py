"""Clause-aware PDF parser, scanned-page detector, OCR dispatcher, and legal chunker."""

from __future__ import annotations

import hashlib
import logging
import re
from typing import Any

import pymupdf
from pydantic import BaseModel, Field

from app.core.exceptions import InvalidUploadError
from app.modules.knowledge_engine.ocr import OCRBackend, OCRPageResult
from app.modules.knowledge_engine.source_vault import (
    ClauseType,
    RegulatorySourceRecord,
    SourceClauseChunk,
)

_CLAUSE_HEADING_RE = re.compile(
    r"^(?:#{1,3}\s+)?(?:"
    r"(?P<syn_id>SYN-CL-\d+[A-Z0-9-]*)\b"
    r"|(?:Clause|Section|Rule|Regulation)\s+(?P<named_id>[A-Z0-9]+(?:[.-][A-Z0-9]+)*)"
    r"|(?P<num_id>\d+(?:\.\d+)+)\s+"
    r")[\s:.-]*(?P<rest>.*)$",
    re.IGNORECASE,
)
_CROSS_REF_RE = re.compile(r"\b(?:SYN-CL-\d+[A-Z0-9-]*|Clause\s+\d+(?:\.\d+)*)\b", re.IGNORECASE)
_FOOTNOTE_RE = re.compile(r"^(?:\[\d+\]|Footnote\s*\d*:|Note\s*:)", re.IGNORECASE)


class ParsedPdfPage(BaseModel):
    """Per-page PDF extraction result retaining native text, tables, footnotes & OCR."""

    page_number: int = Field(ge=1)
    native_text: str = ""
    tables_markdown: list[str] = Field(default_factory=list)
    footnotes: list[str] = Field(default_factory=list)
    is_scanned: bool = False
    ocr_result: OCRPageResult | None = None
    combined_text: str = ""
    word_boxes: list[dict[str, Any]] = Field(default_factory=list)
    extraction_errors: list[str] = Field(default_factory=list)


class ParsedPdfResult(BaseModel):
    """Complete parsed PDF output including unreadable pages & failures."""

    page_count: int = Field(ge=1)
    pages: list[ParsedPdfPage]
    full_text: str
    scanned_pages: list[int] = Field(default_factory=list)
    unreadable_pages: list[int] = Field(default_factory=list)
    extraction_failures: list[str] = Field(default_factory=list)
    ocr_backend_used: str | None = None
    is_mostly_scanned: bool = False


def _format_table_markdown(table_rows: list[list[Any]]) -> str:
    cleaned = [
        [str(cell or "").replace("\n", " ").strip() for cell in row]
        for row in table_rows
        if any(str(c or "").strip() for c in row)
    ]
    if not cleaned:
        return ""
    header = cleaned[0]
    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join("---" for _ in header) + " |",
    ]
    for row in cleaned[1:]:
        padded = row + [""] * max(0, len(header) - len(row))
        lines.append("| " + " | ".join(padded[: len(header)]) + " |")
    return "\n".join(lines)


async def parse_pdf_document(
    pdf_bytes: bytes,
    *,
    ocr_backend: OCRBackend | None = None,
    max_pages: int = 50,
) -> ParsedPdfResult:
    """Parse native PDF text/tables/footnotes cleanly and fall back to real OCR on scans."""
    if not pdf_bytes.startswith(b"%PDF-"):
        raise InvalidUploadError("Uploaded document does not carry a valid %PDF- magic header.")

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise InvalidUploadError(f"Malformed or corrupted PDF binary: {exc}") from exc

    try:
        if doc.needs_pass:
            raise InvalidUploadError("Encrypted password-protected PDFs are not permitted.")
        if doc.page_count < 1:
            raise InvalidUploadError("PDF contains zero pages.")
        if doc.page_count > max_pages:
            raise InvalidUploadError(
                f"PDF has {doc.page_count} pages, exceeding limit of {max_pages} pages."
            )

        pages: list[ParsedPdfPage] = []
        scanned_pages: list[int] = []
        unreadable_pages: list[int] = []
        failures: list[str] = []
        ocr_used: str | None = None

        for idx in range(doc.page_count):
            page_no = idx + 1
            page = doc.load_page(idx)

            # Native reading-order blocks
            blocks = page.get_text("blocks") or []
            sorted_blocks = sorted(
                blocks,
                key=lambda b: (round(float(b[1]), 1), round(float(b[0]), 1)),
            )
            native_lines = [
                str(b[4]).strip()
                for b in sorted_blocks
                if len(b) >= 5 and str(b[4]).strip()
            ]
            native_text = "\n".join(native_lines)

            # Word bounding boxes for downstream provenance highlighting
            words = page.get_text("words") or []
            word_boxes = [
                {
                    "text": str(w[4]),
                    "bbox": [
                        round(float(w[0]), 2),
                        round(float(w[1]), 2),
                        round(float(w[2]), 2),
                        round(float(w[3]), 2),
                    ],
                }
                for w in words[:400]
                if len(w) >= 5 and str(w[4]).strip()
            ]

            # Table extraction when supported by PyMuPDF
            tables_md: list[str] = []
            try:
                finder = page.find_tables()
                for tbl in getattr(finder, "tables", []):
                    md = _format_table_markdown(tbl.extract())
                    if md:
                        tables_md.append(md)
            except Exception as exc:
                logging.getLogger(__name__).debug(
                    "PyMuPDF table extraction skipped on page %s: %s", page_no, exc
                )

            footnotes = [
                ln.strip()
                for ln in native_text.splitlines()
                if _FOOTNOTE_RE.match(ln.strip())
            ]

            has_images = len(page.get_images(full=True)) > 0
            is_scanned = len(native_text.strip()) < 40 and (has_images or not native_text.strip())
            ocr_res: OCRPageResult | None = None
            page_errors: list[str] = []
            combined = native_text

            if is_scanned:
                scanned_pages.append(page_no)
                if ocr_backend is not None:
                    png_bytes = page.get_pixmap(dpi=180).tobytes("png")
                    ocr_res = await ocr_backend.extract_page_text(
                        image_bytes=png_bytes,
                        mime_type="image/png",
                        page_number=page_no,
                    )
                    ocr_used = ocr_res.backend_name
                    if ocr_res.failed:
                        err_msg = ocr_res.error or "OCR extraction failed."
                        page_errors.append(err_msg)
                        failures.append(f"Page {page_no}: {err_msg}")
                    elif ocr_res.extracted_text:
                        combined = ocr_res.extracted_text
                else:
                    msg = (
                        "Scanned or image-only PDF page detected, "
                        "but no OCR backend is configured."
                    )
                    page_errors.append(msg)
                    failures.append(f"Page {page_no}: {msg}")

            # Append extracted Markdown tables cleanly if not already embedded inline
            for tmd in tables_md:
                if tmd not in combined:
                    combined = f"{combined}\n{tmd}".strip()

            if not combined.strip():
                unreadable_pages.append(page_no)
                if not page_errors:
                    msg = f"Page {page_no} yielded empty/unreadable content."
                    page_errors.append(msg)
                    failures.append(msg)

            pages.append(
                ParsedPdfPage(
                    page_number=page_no,
                    native_text=native_text,
                    tables_markdown=tables_md,
                    footnotes=footnotes,
                    is_scanned=is_scanned,
                    ocr_result=ocr_res,
                    combined_text=combined.strip(),
                    word_boxes=word_boxes,
                    extraction_errors=page_errors,
                )
            )
    finally:
        doc.close()

    full_text = "\n\n".join(
        f"[Page {p.page_number}]\n{p.combined_text}" for p in pages if p.combined_text
    )
    return ParsedPdfResult(
        page_count=len(pages),
        pages=pages,
        full_text=full_text,
        scanned_pages=scanned_pages,
        unreadable_pages=unreadable_pages,
        extraction_failures=failures,
        ocr_backend_used=ocr_used,
        is_mostly_scanned=bool(scanned_pages) and len(scanned_pages) >= max(1, len(pages) // 2),
    )


def _detect_clause_type(text: str) -> ClauseType:
    low = text.lower()
    if "| --- |" in text:
        return ClauseType.TABLE
    if low.startswith("definition") or "means and includes" in low:
        return ClauseType.DEFINITION
    if "exception:" in low or "provided that" in low or "except where" in low or "proviso" in low:
        return ClauseType.EXCEPTION
    if "condition:" in low or "subject to" in low or "mandatory" in low:
        return ClauseType.CONDITION
    if _FOOTNOTE_RE.match(text.strip()):
        return ClauseType.FOOTNOTE
    if "see clause" in low or "refer to clause" in low:
        return ClauseType.CROSS_REFERENCE
    return ClauseType.SECTION


def chunk_regulatory_document(
    *,
    pages: list[ParsedPdfPage],
    source: RegulatorySourceRecord,
    max_chunk_chars: int = 1200,
    overlap_chars: int = 120,
) -> list[SourceClauseChunk]:
    """Perform structure-aware legal chunking preserving thresholds, exceptions, and tables.

    Never arbitrarily splits inside a short threshold + exception/proviso pair.
    """
    raw_sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    active_parent_ref: str | None = None

    for page in pages:
        if not page.combined_text.strip():
            continue
        for raw_line in page.combined_text.splitlines():
            line = raw_line.strip()
            if not line:
                if current is not None:
                    current["lines"].append("")
                continue

            heading_match = _CLAUSE_HEADING_RE.match(line)
            if heading_match:
                if current is not None:
                    raw_sections.append(current)
                clause_ref = (
                    heading_match.group("syn_id")
                    or heading_match.group("named_id")
                    or heading_match.group("num_id")
                    or f"P{page.page_number}"
                ).strip()
                rest = (heading_match.group("rest") or "").strip()
                # Track parent clause hierarchy (e.g., 2.1 -> 2, SYN-CL-01-A -> SYN-CL-01)
                if "." in clause_ref and clause_ref.split(".")[0].isdigit():
                    parent = clause_ref.rsplit(".", 1)[0]
                elif clause_ref.startswith("SYN-CL-") and clause_ref.count("-") >= 3:
                    parent = clause_ref.rsplit("-", 1)[0]
                else:
                    parent = active_parent_ref if clause_ref.lower().startswith("sub") else None
                if parent is None:
                    active_parent_ref = clause_ref
                current = {
                    "clause_ref": clause_ref,
                    "parent_clause_ref": parent,
                    "section_title": rest[:140] or clause_ref,
                    "page_number": page.page_number,
                    "lines": [line],
                    "tables": list(page.tables_markdown),
                }
            else:
                if current is None:
                    current = {
                        "clause_ref": f"PAGE-{page.page_number}-INTRO",
                        "parent_clause_ref": None,
                        "section_title": f"Page {page.page_number} Introduction",
                        "page_number": page.page_number,
                        "lines": [line],
                        "tables": list(page.tables_markdown),
                    }
                else:
                    current["lines"].append(line)

    if current is not None:
        raw_sections.append(current)

    chunks: list[SourceClauseChunk] = []
    seen_refs: dict[str, int] = {}

    for sec in raw_sections:
        full_sec_text = re.sub(r"\n{3,}", "\n\n", "\n".join(sec["lines"])).strip()
        if not full_sec_text:
            continue

        # Merge/split oversized clauses carefully ONLY along paragraph boundaries while keeping
        # leading heading/threshold context intact; short threshold+exception stays in ONE chunk!
        sub_parts: list[str] = []
        if len(full_sec_text) <= max_chunk_chars:
            sub_parts = [full_sec_text]
        else:
            paragraphs = [p.strip() for p in full_sec_text.split("\n\n") if p.strip()]
            buf = ""
            header_ctx = paragraphs[0].splitlines()[0] if paragraphs else ""
            for para in paragraphs:
                # Keep exception/proviso attached whenever total remains <= max_chunk_chars * 1.25
                is_attached_cond = any(
                    k in para.lower()
                    for k in ("exception", "provided that", "proviso", "subject to", "| --- |")
                )
                cap = int(max_chunk_chars * 1.25) if is_attached_cond else max_chunk_chars
                if not buf:
                    buf = para
                elif len(buf) + len(para) + 2 <= cap:
                    buf = f"{buf}\n\n{para}"
                else:
                    sub_parts.append(buf)
                    tail_overlap = buf[-overlap_chars:].strip() if overlap_chars > 0 else ""
                    prefix = f"{header_ctx}\n{tail_overlap}".strip()
                    buf = f"{prefix}\n\n{para}".strip()
            if buf:
                sub_parts.append(buf)

        base_ref = str(sec["clause_ref"])
        for idx, part_text in enumerate(sub_parts):
            seen_refs[base_ref] = seen_refs.get(base_ref, 0) + 1
            suffix = "" if seen_refs[base_ref] == 1 else f"#part{seen_refs[base_ref]}"
            ref = f"{base_ref}{suffix}"
            clause_hash = hashlib.sha256(part_text.encode("utf-8")).hexdigest()
            cross_refs = sorted(set(_CROSS_REF_RE.findall(part_text)) - {base_ref})
            chunks.append(
                SourceClauseChunk(
                    source_id=source.source_id,
                    source_code=source.source_code,
                    source_version=source.version_label,
                    clause_ref=ref,
                    parent_clause_ref=(
                        base_ref if idx > 0 else sec["parent_clause_ref"]
                    ),
                    section_title=str(sec["section_title"]),
                    clause_type=_detect_clause_type(part_text),
                    page_number=int(sec["page_number"]),
                    clause_text=part_text,
                    clause_hash=clause_hash,
                    preserved_tables=[t for t in sec["tables"] if t in part_text],
                    cross_references=cross_refs,
                    metadata_json={
                        "is_synthetic": source.is_synthetic,
                        "journey_code": source.journey_code,
                        "environment_classification": source.environment_classification.value,
                        "permitted_use": source.permitted_use.value,
                        "jurisdiction": source.jurisdiction,
                        "effective_date": (
                            source.effective_date.isoformat() if source.effective_date else None
                        ),
                    },
                )
            )

    return chunks
