"""Text of uploaded TXT/MD, DOCX and PDF files. Scanned PDFs contain pictures instead of text, which this does not read."""
from __future__ import annotations

import io
import logging
import re
import time
import zipfile
import zlib

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.CRITICAL)  # it reports every oddity of a file, which can quote its text

MAX_TEXT = 200_000  # characters kept of one document
MAX_PDF_SECONDS = 20
MAX_UNPACKED = 50 * 1_048_576  # a tiny file can unpack to gigabytes; anything beyond this is not read


def _docx_text(buf: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(buf)) as z:
            if z.getinfo("word/document.xml").file_size > MAX_UNPACKED:
                return ""
            xml = z.read("word/document.xml").decode("utf8", errors="replace")
    except Exception:
        return ""
    if not xml:
        return ""
    xml = xml.replace("</w:p>", "\n").replace("<w:tab/>", "\t")
    xml = re.sub(r"<[^>]+>", "", xml)
    xml = xml.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"').replace("&apos;", "'")
    xml = re.sub(r"\n{3,}", "\n\n", xml)
    return xml.strip()


_STREAM = re.compile(r"<<(.*?)>>\s*stream\r?\n(.*?)\r?\nendstream", re.S)
_STRINGS = re.compile(r"\((?:\\.|[^\\)])*\)\s*T[jJ']|\[(?:[^\]])*\]\s*TJ", re.S)
_PART = re.compile(r"\((?:\\.|[^\\)])*\)", re.S)


def _pdf_text(buf: bytes) -> str:
    try:
        started, pages, size = time.monotonic(), [], 0
        for page in PdfReader(io.BytesIO(buf)).pages:
            pages.append(page.extract_text() or "")
            size += len(pages[-1])
            if size > MAX_TEXT or time.monotonic() - started > MAX_PDF_SECONDS:
                break
        text = re.sub(r"[ \t]+", " ", "\n\n".join(pages)).strip()
        if text:
            return text
    except Exception:  # damaged, or protected with a password
        pass
    return _simple_pdf_text(buf)


def _simple_pdf_text(buf: bytes) -> str:
    """Reads the text commands of an incomplete PDF that pypdf refuses."""
    raw = buf.decode("latin1")
    out: list[str] = []
    budget = MAX_UNPACKED
    for m in _STREAM.finditer(raw):
        content = m.group(2)
        if "FlateDecode" in m.group(1):
            try:
                unpacker = zlib.decompressobj()
                data = unpacker.decompress(content.encode("latin1"), budget)
            except Exception:
                continue
            if unpacker.unconsumed_tail:
                return ""
            budget = max(1, budget - len(data))
            content = data.decode("latin1")
        for s in _STRINGS.findall(content):
            parts = _PART.findall(s)
            out.append("".join(re.sub(r"\\([()\\])", r"\1", x[1:-1]).replace("\\n", "\n") for x in parts))
    return re.sub(r"\s+", " ", " ".join(out)).strip()


def extract_text(name: str, buf: bytes) -> str:
    ext = name.split(".")[-1].lower()
    try:
        if ext in ("txt", "md"):
            return buf.decode("utf8", errors="replace")
        if ext == "docx":
            return _docx_text(buf)
        if ext == "pdf":
            return _pdf_text(buf)
    except Exception:
        return ""
    return ""
