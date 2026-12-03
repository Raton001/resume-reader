"""Resume text extraction for PDF, DOCX, DOC and TXT, plus text normalization.

Besides plain text, extractors return lightweight layout hints (font size, bold, style) for the first
lines of the document, which the name detector uses (names are usually the largest/boldest text on top).
"""

import logging
import re
import shutil
import struct
import subprocess
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from app.core.config import settings
from app.models.enums import FileType

log = logging.getLogger(__name__)


class ExtractionError(Exception):
    """The document text could not be extracted (permanent failure)."""


@dataclass
class TextBlock:
    text: str
    size: float | None = None
    bold: bool = False
    style: str | None = None
    order: int = 0


@dataclass
class ExtractedDocument:
    text: str
    blocks: list[TextBlock] = field(default_factory=list)
    page_count: int = 1
    method: str = ""
    warnings: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------- normalization
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)
_SPACES = re.compile(r"[ \t  -   　]+")
_MANY_NEWLINES = re.compile(r"\n{3,}")
_BULLETS = re.compile(r"^[•●▪■◆◦‣∙·*\-–]+[ \t]*(?=\S)", re.M)


def normalize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = text.translate(_ZERO_WIDTH)
    text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\x0b", "\n").replace("\x0c", "\n")
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    text = _SPACES.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    text = _BULLETS.sub("", text)
    text = _MANY_NEWLINES.sub("\n\n", text)
    return text.strip()[: settings.MAX_TEXT_CHARS]


# --------------------------------------------------------------------------- PDF
def extract_pdf(path: Path) -> ExtractedDocument:
    import pymupdf

    try:
        doc = pymupdf.open(str(path))
    except Exception as exc:  # pymupdf raises various internal error types
        raise ExtractionError(f"Could not open PDF: {exc}") from exc
    with doc:
        if doc.needs_pass:
            raise ExtractionError("PDF is password protected")
        pages_text: list[str] = []
        blocks: list[TextBlock] = []
        for pno, page in enumerate(doc):
            pages_text.append(page.get_text("text", sort=True))
            if pno == 0:
                blocks = _pdf_first_page_blocks(page)
        text = "\n".join(pages_text)
        if len(text.strip()) < 20:
            raise ExtractionError(
                "PDF contains no extractable text (it may be a scanned image; OCR is not enabled)"
            )
        return ExtractedDocument(text=text, blocks=blocks, page_count=doc.page_count, method="pymupdf")


def _pdf_first_page_blocks(page) -> list[TextBlock]:
    out: list[TextBlock] = []
    data = page.get_text("dict", sort=True)
    order = 0
    for block in data.get("blocks", []):
        for line in block.get("lines", []):
            spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
            if not spans:
                continue
            text = " ".join(s["text"].strip() for s in spans)
            size = max(s.get("size", 0) for s in spans)
            bold = all((s.get("flags", 0) & 16) or "bold" in s.get("font", "").lower() for s in spans)
            out.append(TextBlock(text=text, size=round(size, 1), bold=bool(bold), order=order))
            order += 1
            if order >= 60:
                return out
    return out


# --------------------------------------------------------------------------- DOCX
def extract_docx(path: Path) -> ExtractedDocument:
    import docx
    from docx.oxml.ns import qn
    from docx.text.paragraph import Paragraph

    try:
        document = docx.Document(str(path))
    except Exception as exc:
        raise ExtractionError(f"Could not open DOCX: {exc}") from exc

    lines: list[str] = []
    blocks: list[TextBlock] = []
    fallback_tag = "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback"

    def para_info(p_el, parent) -> TextBlock | None:
        para = Paragraph(p_el, parent)
        text = para.text.strip()
        if not text:
            return None
        style = para.style.name if para.style is not None else None
        sizes = [r.font.size.pt for r in para.runs if r.font.size is not None]
        if not sizes and para.style is not None and para.style.font.size is not None:
            sizes = [para.style.font.size.pt]
        runs_with_text = [r for r in para.runs if r.text.strip()]
        bold = bool(runs_with_text) and all(
            r.bold or (r.bold is None and para.style is not None and para.style.font.bold) for r in runs_with_text
        )
        return TextBlock(text=text, size=max(sizes) if sizes else None, bold=bool(bold), style=style)

    # Headers often carry the candidate's name/contact details: put them first.
    seen_headers: set[int] = set()
    for section in document.sections:
        for header in (section.first_page_header, section.header):
            try:
                if header is None or header.is_linked_to_previous:
                    continue
                el = header._element
            except Exception:  # malformed header part: skip it, body text is still extracted
                log.debug("Skipping unreadable DOCX header", exc_info=True)
                continue
            if id(el) in seen_headers:
                continue
            seen_headers.add(id(el))
            for p_el in el.iter(qn("w:p")):
                info = para_info(p_el, header)
                if info:
                    lines.append(info.text)
                    blocks.append(info)

    body = document.element.body
    for p_el in body.iter(qn("w:p")):
        # Text boxes are stored twice (DrawingML + VML fallback); skip the fallback copy.
        anc = p_el.getparent()
        skip = False
        while anc is not None:
            if anc.tag == fallback_tag:
                skip = True
                break
            anc = anc.getparent()
        if skip:
            continue
        info = para_info(p_el, document._body)
        if info:
            lines.append(info.text)
            if len(blocks) < 60:
                blocks.append(info)

    for i, b in enumerate(blocks):
        b.order = i
    text = "\n".join(lines)
    if not text.strip():
        raise ExtractionError("DOCX document contains no text")
    return ExtractedDocument(text=text, blocks=blocks, method="python-docx")


# --------------------------------------------------------------------------- DOC (Word 97-2003)
def extract_doc(path: Path) -> ExtractedDocument:
    errors: list[str] = []
    try:
        text = _doc_piece_table_text(path)
        if text.strip():
            return ExtractedDocument(text=text, blocks=_blocks_from_text(text), method="ole-piece-table")
        errors.append("no text found in WordDocument stream")
    except ExtractionError as exc:
        errors.append(str(exc))
    except Exception as exc:  # malformed structures
        errors.append(f"binary parser failed: {exc}")

    antiword = shutil.which("antiword")
    if antiword:
        try:
            res = subprocess.run(
                [antiword, "-w", "0", str(path)], capture_output=True, timeout=60, check=False
            )
            text = res.stdout.decode("utf-8", errors="replace")
            if res.returncode == 0 and text.strip():
                return ExtractedDocument(text=text, blocks=_blocks_from_text(text), method="antiword")
            errors.append(f"antiword: {res.stderr.decode(errors='replace')[:200]}")
        except subprocess.TimeoutExpired:
            errors.append("antiword timed out")
    raise ExtractionError("Could not extract text from DOC file: " + "; ".join(errors))


_CP1252_SPECIAL = {0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x8B, 0x8C, 0x91, 0x92, 0x93, 0x94,
                   0x95, 0x96, 0x97, 0x98, 0x99, 0x9A, 0x9B, 0x9C, 0x9F}


def _doc_piece_table_text(path: Path) -> str:
    import olefile

    if not olefile.isOleFile(str(path)):
        raise ExtractionError("Not an OLE2 compound document")
    with olefile.OleFileIO(str(path)) as ole:
        if not ole.exists("WordDocument"):
            raise ExtractionError("Not a Word document (WordDocument stream missing)")
        wd = ole.openstream("WordDocument").read()
        if len(wd) < 0x200:
            raise ExtractionError("WordDocument stream too short")
        ident, = struct.unpack_from("<H", wd, 0)
        if ident != 0xA5EC:
            raise ExtractionError("Unsupported Word binary format (pre-Word 97)")
        flags, = struct.unpack_from("<H", wd, 0x0A)
        if flags & 0x0100:
            raise ExtractionError("DOC file is encrypted")
        table_name = "1Table" if flags & 0x0200 else "0Table"
        if not ole.exists(table_name):
            raise ExtractionError(f"Table stream {table_name} missing")
        table = ole.openstream(table_name).read()

        csw, = struct.unpack_from("<H", wd, 0x20)
        pos = 0x22 + csw * 2
        cslw, = struct.unpack_from("<H", wd, pos)
        pos += 2 + cslw * 4
        pos += 2  # cbRgFcLcb
        fc_clx, lcb_clx = struct.unpack_from("<II", wd, pos + 33 * 8)
        clx = table[fc_clx: fc_clx + lcb_clx]
        if not clx:
            raise ExtractionError("Piece table (Clx) not found")

        i = 0
        while i < len(clx) and clx[i] == 0x01:  # skip Prc (property modifiers)
            cb, = struct.unpack_from("<h", clx, i + 1)
            i += 3 + cb
        if i >= len(clx) or clx[i] != 0x02:
            raise ExtractionError("Invalid piece table")
        lcb, = struct.unpack_from("<I", clx, i + 1)
        plc = clx[i + 5: i + 5 + lcb]
        n = (lcb - 4) // 12
        cps = struct.unpack_from(f"<{n + 1}I", plc, 0)
        parts: list[str] = []
        for k in range(n):
            pcd_off = (n + 1) * 4 + k * 8
            fc, = struct.unpack_from("<I", plc, pcd_off + 2)
            cch = cps[k + 1] - cps[k]
            if cch <= 0:
                continue
            compressed = bool(fc & 0x40000000)
            fc &= 0x3FFFFFFF
            if compressed:
                raw = wd[fc // 2: fc // 2 + cch]
                parts.append(raw.decode("cp1252", errors="replace"))
            else:
                raw = wd[fc: fc + 2 * cch]
                parts.append(raw.decode("utf-16-le", errors="replace"))
        return _clean_word_text("".join(parts))


def _clean_word_text(s: str) -> str:
    # Field codes: \x13 instruction \x14 result \x15  -> keep result only.
    out: list[str] = []
    depth_instr = 0
    stack: list[bool] = []  # True while inside instruction part
    for ch in s:
        if ch == "\x13":
            stack.append(True)
            depth_instr += 1
            continue
        if ch == "\x14":
            if stack and stack[-1]:
                stack[-1] = False
                depth_instr -= 1
            continue
        if ch == "\x15":
            if stack:
                if stack.pop():
                    depth_instr -= 1
            continue
        if depth_instr > 0:
            continue
        if ch in "\r\x0b\x0c":
            out.append("\n")
        elif ch == "\x07":
            out.append("\t")
        elif ch in "\x01\x08":
            continue
        else:
            out.append(ch)
    return "".join(out)


# --------------------------------------------------------------------------- TXT
def extract_txt(path: Path) -> ExtractedDocument:
    from charset_normalizer import from_bytes

    data = path.read_bytes()
    if data.startswith(b"\xef\xbb\xbf"):
        text = data[3:].decode("utf-8", errors="replace")
    elif data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16", errors="replace")
    else:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            best = from_bytes(data).best()
            text = str(best) if best is not None else data.decode("latin-1", errors="replace")
    if not text.strip():
        raise ExtractionError("Text file is empty")
    return ExtractedDocument(text=text, blocks=_blocks_from_text(text), method="text")


def _blocks_from_text(text: str) -> list[TextBlock]:
    blocks = []
    for line in text.splitlines():
        line = line.strip()
        if line:
            blocks.append(TextBlock(text=line, order=len(blocks)))
        if len(blocks) >= 60:
            break
    return blocks


EXTRACTORS = {
    FileType.PDF: extract_pdf,
    FileType.DOCX: extract_docx,
    FileType.DOC: extract_doc,
    FileType.TXT: extract_txt,
}


def extract_document(path: Path, file_type: FileType | str) -> ExtractedDocument:
    ft = FileType(file_type)
    if ft not in EXTRACTORS:
        raise ExtractionError(f"Unsupported resume type: {ft}")
    doc = EXTRACTORS[ft](path)
    doc.text = normalize_text(doc.text)
    for b in doc.blocks:
        b.text = normalize_text(b.text)
    doc.blocks = [b for b in doc.blocks if b.text]
    if not doc.text:
        raise ExtractionError("No text could be extracted from the document")
    return doc
