"""The document library: read the catalog, pull each source's text, cut it into chunks.

PDFs are read page by page (by OCR when the catalog says `ocr = true`); markdown by section. A chunk stays inside one page or
section, never splits a line (in a datasheet a line is usually one table row), and
holds about MAX_WORDS words. Each chunk keeps its page or section for citations.
"""

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

from . import ocr

SOURCES = Path(__file__).resolve().parents[1] / "sources"
# Public datasheet PDFs live in the repository's "Solar Datasheets" folder; Docker copies it to DATASHEETS_DIR.
DATASHEETS = Path(os.getenv("DATASHEETS_DIR") or Path(__file__).resolve().parents[3] / "Solar Datasheets")
OCR_CACHE = SOURCES / "ocr"
MAX_WORDS = 120


@dataclass
class Part:
    """A unit of source text: one PDF page, or one markdown section."""
    page: int | None
    section: str | None
    lines: list[str]
    second_reading: list[str] | None = None  # OCR pages only: the other reading, to check specs against


@dataclass
class Chunk:
    n: int
    page: int | None
    section: str | None
    text: str


@dataclass
class Document:
    id: str
    title: str
    type: str
    origin: str
    file: str
    summary: str
    pages: int | None  # PDF pages used; None for markdown
    parts: list[Part] = field(default_factory=list)
    chunks: list[Chunk] = field(default_factory=list)


def _lines(text: str, from_ocr: bool = False) -> list[str]:
    # Keep lines with a real word in them; drop chart axis ticks and drawing dimensions ("1805±2", "24", "GR").
    # OCR also scatters stray marks ("=", "—", "~") on and between words: strip them off the front.
    if from_ocr:
        text = "\n".join(" ".join(re.sub(r"^[^\w(+−-]+", "", w) for w in l.split()) for l in text.splitlines())
    lines = [" ".join(l.split()) for l in text.splitlines()]
    return [l for l in lines if re.search(r"[A-Za-z]{2}", l)]


def read_pdf(path: Path, pages: list[int] | None = None, use_ocr: bool = False) -> tuple[list[Part], int]:
    """The pages' text, and how many pages were read."""
    if use_ocr:  # from the cached readings: pypdf never opens the file
        readings = ocr.readings(path, OCR_CACHE)
        texts = {n: (_lines(a, from_ocr=True), _lines(b, from_ocr=True)) for n, (a, b) in readings.items()}
    else:
        reader = PdfReader(path)  # some datasheets are encrypted with an empty password: pypdf opens them itself
        texts = {n: (_lines(page.extract_text() or ""), None) for n, page in enumerate(reader.pages, 1)}
    first, last = pages or (1, len(texts))
    parts = []
    for n in range(first, last + 1):
        lines, second = texts[n]
        if sum(len(l.split()) for l in lines) >= 10:  # skip cover pages
            parts.append(Part(n, None, lines, second))
    return parts, last - first + 1


def read_markdown(path: Path) -> list[Part]:
    parts, section, lines = [], None, []
    for raw in path.read_text().splitlines():
        line = raw.strip()
        if line.startswith("#"):
            if lines:
                parts.append(Part(None, section, lines))
            section, lines = line.lstrip("#").strip(), []
        elif re.fullmatch(r"\|[\s|:-]+\|", line) or not line:
            continue  # table separator rows and blank lines
        else:
            lines.append(" | ".join(c.strip() for c in line.strip("|").split("|")) if line.startswith("|") else line)
    if lines:
        parts.append(Part(None, section, lines))
    return parts


def chunk(parts: list[Part]) -> list[Chunk]:
    chunks = []
    for part in parts:
        units = []
        for line in part.lines:  # a very long paragraph is split at sentence ends
            units += re.split(r"(?<=[.;])\s+", line) if len(line.split()) > MAX_WORDS else [line]
        current = []
        for unit in units:
            if current and sum(len(u.split()) for u in current) + len(unit.split()) > MAX_WORDS:
                chunks.append(Chunk(len(chunks), part.page, part.section, "\n".join(current)))
                current = []
            current.append(unit)
        if current:
            chunks.append(Chunk(len(chunks), part.page, part.section, "\n".join(current)))
    return chunks


def load_catalog(root: Path = SOURCES) -> list[dict]:
    return tomllib.loads((root / "catalog.toml").read_text())["document"]


def load_library(root: Path = SOURCES, datasheets: Path = DATASHEETS) -> list[Document]:
    docs = []
    for entry in load_catalog(root):
        path = (datasheets if entry["origin"] == "public" else root) / entry["file"]
        if path.suffix.lower() == ".pdf":
            parts, pages = read_pdf(path, entry.get("pages"), entry.get("ocr", False))
        else:
            parts, pages = read_markdown(path), None
        doc = Document(entry["id"], entry["title"], entry["type"], entry["origin"], entry["file"],
                       entry.get("summary", ""), pages, parts)
        doc.chunks = chunk(parts)
        docs.append(doc)
    return docs
