from __future__ import annotations

import json
from abc import ABC, abstractmethod
from pathlib import Path


from app.core.exceptions import AppError
from app.schemas.knowledge_workspace import ParsedSection


class BaseDocumentParser(ABC):
    @abstractmethod
    def parse(self, path: Path) -> list[ParsedSection]:
        raise NotImplementedError


class PDFTextParser(BaseDocumentParser):
    def __init__(self, max_pages: int = 500) -> None:
        self.max_pages = max_pages

    def parse(self, path: Path) -> list[ParsedSection]:
        try:
            from pypdf import PdfReader
        except ImportError as exc:
            raise AppError("PDF parser dependency is unavailable.", error_code="pdf_dependency_missing", status_code=503) from exc

        try:
            reader = PdfReader(str(path), strict=True)
            if reader.is_encrypted:
                try:
                    decrypted = reader.decrypt("")
                except Exception:
                    decrypted = 0
                if not decrypted:
                    raise AppError("The PDF is password-protected.", error_code="encrypted_pdf", status_code=422)
            if len(reader.pages) > self.max_pages:
                raise AppError("The PDF exceeds the configured page limit.", error_code="too_many_pages", status_code=413)
            sections: list[ParsedSection] = []
            missing_pages: list[int] = []
            for index, page in enumerate(reader.pages, start=1):
                text = (page.extract_text() or "").strip()
                if not text:
                    missing_pages.append(index)
                    continue
                lines = [line.strip() for line in text.splitlines() if line.strip()]
                title = (lines[0] if lines else f"第 {index} 页")[:200]
                sections.append(
                    ParsedSection(
                        title=title,
                        content="\n".join(lines),
                        page_start=index,
                        page_end=index,
                        section_path=f"第 {index} 页",
                        locator={"page_start": index, "page_end": index},
                    )
                )
        except AppError:
            raise
        except Exception as exc:
            raise AppError("The PDF could not be parsed.", error_code="invalid_pdf", status_code=422) from exc

        if missing_pages:
            raise AppError(
                "This PDF has pages without extractable text and needs OCR before a complete import.",
                error_code="needs_ocr",
                status_code=422,
            )
        if not sections:
            raise AppError("This PDF contains no extractable text and needs OCR.", error_code="needs_ocr", status_code=422)
        return sections


class JSONKnowledgeParser(BaseDocumentParser):
    def parse(self, path: Path) -> list[ParsedSection]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise AppError("The JSON document is invalid.", error_code="invalid_json", status_code=422) from exc
        if isinstance(payload, dict):
            payload = payload.get("entries")
        if not isinstance(payload, list):
            raise AppError("JSON knowledge must be an array or contain an entries array.", error_code="invalid_json_shape", status_code=422)

        sections: list[ParsedSection] = []
        for index, item in enumerate(payload, start=1):
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            content = str(item.get("content") or "").strip()
            if not title or not content:
                continue
            stable_id = str(item.get("stable_id") or item.get("id") or "").strip() or None
            section_path = str(item.get("section_path") or "").strip() or None
            sections.append(
                ParsedSection(
                    title=title[:200],
                    content=content,
                    section_path=section_path or f"条目 {index}",
                    stable_id=stable_id,
                    locator={"entry_index": index, "section_path": section_path or f"条目 {index}"},
                )
            )
        if not sections:
            raise AppError("The JSON document contains no valid knowledge entries.", error_code="empty_document", status_code=422)
        return sections


class DOCXKnowledgeParser(BaseDocumentParser):
    """Read headings and paragraphs without flattening their document order."""

    def parse(self, path: Path) -> list[ParsedSection]:
        try:
            from docx import Document
            document = Document(str(path))
        except ImportError as exc:
            raise AppError("DOCX parser dependency is unavailable.", error_code="docx_dependency_missing", status_code=503) from exc
        except Exception as exc:
            raise AppError("The DOCX document could not be parsed.", error_code="invalid_docx", status_code=422) from exc

        sections: list[ParsedSection] = []
        current_title: str | None = None
        current_path: str | None = None
        paragraphs: list[str] = []

        def flush() -> None:
            if not paragraphs:
                return
            index = len(sections) + 1
            content = "\n".join(paragraphs).strip()
            if content:
                sections.append(
                    ParsedSection(
                        title=(current_title or f"段落 {index}")[:200],
                        content=content,
                        section_path=current_path or f"段落 {index}",
                        locator={"paragraph_start": index, "section_path": current_path or f"段落 {index}"},
                    )
                )

        for paragraph_index, paragraph in enumerate(document.paragraphs, start=1):
            text = paragraph.text.strip()
            if not text:
                continue
            style_name = (paragraph.style.name or "").casefold() if paragraph.style else ""
            if "heading" in style_name or "标题" in style_name:
                flush()
                paragraphs = []
                current_title = text
                current_path = f"段落 {paragraph_index}: {text[:100]}"
            else:
                paragraphs.append(text)
        flush()
        if not sections:
            raise AppError("The DOCX document contains no readable paragraphs.", error_code="empty_document", status_code=422)
        return sections


class XLSXKnowledgeParser(BaseDocumentParser):
    """Preserve worksheet headings and row values as independently reviewable blocks."""

    def parse(self, path: Path) -> list[ParsedSection]:
        try:
            from openpyxl import load_workbook
            workbook = load_workbook(filename=path, read_only=True, data_only=True)
        except ImportError as exc:
            raise AppError("XLSX parser dependency is unavailable.", error_code="xlsx_dependency_missing", status_code=503) from exc
        except Exception as exc:
            raise AppError("The XLSX workbook could not be parsed.", error_code="invalid_xlsx", status_code=422) from exc

        sections: list[ParsedSection] = []
        try:
            for sheet in workbook.worksheets:
                rows = list(sheet.iter_rows(values_only=True))
                nonempty_rows = [row for row in rows if any(value is not None and str(value).strip() for value in row)]
                if not nonempty_rows:
                    continue
                headers = [str(value).strip() if value is not None else f"列 {index}" for index, value in enumerate(nonempty_rows[0], start=1)]
                for row_number, row in enumerate(rows[1:], start=2):
                    cells = [str(value).strip() if value is not None else "" for value in row]
                    if not any(cells):
                        continue
                    pairs = [f"{header}: {value}" for header, value in zip(headers, cells, strict=False) if value]
                    if not pairs:
                        continue
                    title = cells[0] or f"{sheet.title} 第 {row_number} 行"
                    sections.append(
                        ParsedSection(
                            title=title[:200],
                            content="\n".join(pairs),
                            section_path=f"{sheet.title}!{row_number}",
                            stable_id=f"{sheet.title}:{row_number}",
                            content_type="table_row",
                            locator={"sheet": sheet.title, "row_start": row_number, "row_end": row_number, "headers": headers},
                        )
                    )
        finally:
            workbook.close()
        if not sections:
            raise AppError("The XLSX workbook contains no readable data rows.", error_code="empty_document", status_code=422)
        return sections


class OCRRequiredParser(BaseDocumentParser):
    def parse(self, path: Path) -> list[ParsedSection]:
        raise AppError(
            "This document needs a configured OCR/complex-document parser service.",
            error_code="needs_ocr",
            status_code=422,
        )


def parser_for_path(path: Path, max_pages: int = 500) -> BaseDocumentParser:
    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return PDFTextParser(max_pages=max_pages)
    if suffix == ".json":
        return JSONKnowledgeParser()
    if suffix == ".docx":
        return DOCXKnowledgeParser()
    if suffix == ".xlsx":
        return XLSXKnowledgeParser()
    if suffix in {".png", ".jpg", ".jpeg"}:
        return OCRRequiredParser()
    raise AppError("This knowledge document type is not supported.", error_code="unsupported_file_type", status_code=415)
