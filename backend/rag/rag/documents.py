"""The document library: read the catalog, pull each source's text, cut it into chunks.

PDFs are read page by page; markdown by section. A chunk stays inside one page or
section, never splits a line (in a datasheet a line is usually one table row), and
holds about MAX_WORDS words. Each chunk keeps its page or section for citations.
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader

SOURCES = Path(__file__).resolve().parents[1] / "sources"
MAX_WORDS = 120


@dataclass
class Part:
    """A unit of source text: one PDF page, or one markdown section."""
    page: int | None
    section: str | None
    lines: list[str]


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


def read_pdf(path: Path, pages: list[int] | None = None) -> list[Part]:
    reader = PdfReader(path)  # some datasheets are encrypted with an empty password: pypdf opens them itself
    first, last = pages or (1, len(reader.pages))
    parts = []
    for n in range(first, last + 1):
        # Keep lines with a real word in them; drop chart axis ticks and drawing dimensions ("1805±2", "24", "GR").
        lines = [" ".join(l.split()) for l in (reader.pages[n - 1].extract_text() or "").splitlines()]
        lines = [l for l in lines if re.search(r"[A-Za-z]{2}", l)]
        if sum(len(l.split()) for l in lines) >= 10:  # skip cover pages
            parts.append(Part(n, None, lines))
    return parts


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


def load_library(root: Path = SOURCES) -> list[Document]:
    docs = []
    for entry in load_catalog(root):
        path = root / entry["file"]
        if path.suffix.lower() == ".pdf":
            parts = read_pdf(path, entry.get("pages"))
            first, last = entry.get("pages") or (1, len(PdfReader(path).pages))
            pages = last - first + 1
        else:
            parts, pages = read_markdown(path), None
        doc = Document(entry["id"], entry["title"], entry["type"], entry["origin"], entry["file"],
                       entry.get("summary", ""), pages, parts)
        doc.chunks = chunk(parts)
        docs.append(doc)
    return docs
