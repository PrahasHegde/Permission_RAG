"""Turn an uploaded file into plain text. Uploads are untrusted: sizes are bounded."""
from __future__ import annotations

import io
import re
import zipfile
from html.parser import HTMLParser
from pathlib import PurePath

from .errors import Invalid

SUPPORTED = (".md", ".markdown", ".txt", ".html", ".htm", ".pdf", ".docx")
MAX_TEXT_CHARS = 500_000
_MAX_UNZIPPED = 100 * 1024 * 1024
_MAX_PDF_PAGES = 1_000


def extract_text(filename: str, data: bytes) -> str:
    ext = PurePath(filename).suffix.lower()
    if ext not in SUPPORTED:
        raise Invalid(f"unsupported file type {ext or '(none)'}; use one of {', '.join(SUPPORTED)}")
    try:
        text = {".pdf": _pdf, ".docx": _docx, ".html": _html, ".htm": _html}.get(ext, _plain)(data)
    except Invalid:
        raise
    except Exception as e:  # noqa: BLE001 - parsers raise many types on malformed input
        raise Invalid(f"could not read {filename}: the file is damaged or not really a {ext} file") from e
    text = re.sub(r"\n{3,}", "\n\n", text.replace("\r\n", "\n").replace("\x00", "")).strip()
    if not text:
        raise Invalid("no text found in the file (scanned PDFs need OCR first)")
    check_length(text)
    return text


def check_length(text: str) -> None:
    if len(text) > MAX_TEXT_CHARS:
        raise Invalid(f"document is too long ({len(text):,} characters; the limit is {MAX_TEXT_CHARS:,})")


def _plain(data: bytes) -> str:
    if b"\x00" in data and not data.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise Invalid("this looks like a binary file, not text")
    for encoding in ("utf-16",) if data.startswith((b"\xff\xfe", b"\xfe\xff")) else ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def _pdf(data: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(""):
        raise Invalid("the PDF is password-protected")
    if len(reader.pages) > _MAX_PDF_PAGES:
        raise Invalid(f"the PDF has more than {_MAX_PDF_PAGES} pages")
    return "\n\n".join(page.extract_text() or "" for page in reader.pages)


def _docx(data: bytes) -> str:
    from docx import Document as open_docx
    from docx.table import Table

    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if sum(i.file_size for i in z.infolist()) > _MAX_UNZIPPED:
            raise Invalid("the document is too large when unpacked")
    parts = []
    for block in open_docx(io.BytesIO(data)).iter_inner_content():
        if isinstance(block, Table):
            parts.append("\n".join(" | ".join(cell.text.strip() for cell in row.cells) for row in block.rows))
        else:
            level = re.match(r"Heading (\d)", block.style.name or "") if block.style else None
            parts.append(f"{'#' * int(level[1])} {block.text}" if level and block.text else block.text)
    return "\n\n".join(p for p in parts if p.strip())


class _TextFromHTML(HTMLParser):
    _BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table", "ul", "ol"}
    _SKIP = {"script", "style", "noscript", "template"}

    def __init__(self) -> None:
        super().__init__()
        self.out: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag, attrs):
        self._skipping += tag in self._SKIP
        if tag in self._BLOCK:
            self.out.append("\n\n")

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skipping:
            self._skipping -= 1
        if tag in self._BLOCK:
            self.out.append("\n\n")

    def handle_data(self, data):
        if not self._skipping:
            self.out.append(re.sub(r"\s+", " ", data))


def _html(data: bytes) -> str:
    parser = _TextFromHTML()
    parser.feed(_plain(data))
    return re.sub(r"[ \t]*\n[ \t]*", "\n", "".join(parser.out))
