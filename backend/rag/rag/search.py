"""Keyword retrieval: BM25 over the chunks, with a tokenizer that knows datasheet spelling.

Datasheets are dense with exact terms (Voc, Pmax, 400 W, SOP numbers), which is
what keyword ranking is good at; the library is a few dozen chunks, so the index
is built in memory in milliseconds. Each chunk is indexed with its document title
and section, so "SLC-400M" or "Laminator" in a question finds chunks that never
repeat the name in their own text.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

K1, B = 1.2, 0.75

STOPWORDS = set("""a an and are as at be by can do does for from has have how i in is it its me my of on or our
should that the their there these this to we what when where which who why will with you s t""".split())
# One spelling per idea: datasheets write "Temperature Coefficient (Pmax)", "TEMP. COEFF.", "VMPP"...
SAME = {"temperature": "temp", "coefficient": "coeff", "coeffs": "coeff", "coef": "coeff",
        "vmpp": "vmp", "impp": "imp", "pmpp": "pmax", "watt": "w", "watts": "w", "wp": "w",
        "panel": "module"}
IRRADIANCE = re.compile(r"\bw\s*/\s*m(?:²|2|\?)?|\bwim\b\??")  # also as OCR reads it: "W/m?", "Wim"
SUFFIXES = ("ational", "ation", "ating", "ated", "ity", "ing", "ers", "er", "ed", "es", "s")


def stem(t: str) -> str:
    """Fold endings so 'binned', 'binning' and 'bins' all match 'bin'. Crude, but the same on both sides."""
    if len(t) <= 3 or not t.isalpha():
        return t
    for s in SUFFIXES:
        if t.endswith(s) and len(t) - len(s) >= 3:
            if s == "es" and not t[:-2].endswith(("s", "x", "ch", "sh")):
                s = "s"
            if s == "s" and t.endswith(("ss", "us", "is")):
                return t
            t = t[:-len(s)]
            return t[:-1] if len(t) > 3 and t[-1] == t[-2] and t[-1] not in "lsz" else t
    return t


def tokens(text: str) -> list[str]:
    """Lowercase words and numbers. '400W' -> 400, w; 'SLC-400M' -> slc, 400, m; endings folded."""
    out = []
    text = IRRADIANCE.sub(" irradiance ", text.lower())  # "400 W/m²" is light on the module, not "400 W"
    for t in re.findall(r"[a-z]+|\d+(?:\.\d+)?", text):
        if t not in STOPWORDS:
            t = stem(SAME.get(t, t))
            out.append(SAME.get(t, t))
    return out


@dataclass
class Hit:
    score: float
    doc_id: str
    doc: str
    chunk: int
    page: int | None
    section: str | None
    text: str


class Index:
    """chunks: dicts with doc_id, doc (title), chunk, page, section, text."""

    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.terms = [Counter(tokens(f"{c['doc']} {c['section'] or ''} {c['text']}")) for c in chunks]
        self.lengths = [sum(t.values()) for t in self.terms]
        self.avg = sum(self.lengths) / len(chunks) if chunks else 0
        df = Counter(term for t in self.terms for term in t)
        n = len(chunks)
        self.idf = {term: math.log(1 + (n - f + 0.5) / (f + 0.5)) for term, f in df.items()}

    def search(self, query: str, k: int = 3) -> list[Hit]:
        q = set(tokens(query))
        scored = []
        for c, tf, length in zip(self.chunks, self.terms, self.lengths):
            score = sum(self.idf[t] * tf[t] * (K1 + 1) / (tf[t] + K1 * (1 - B + B * length / self.avg))
                        for t in q if t in tf)
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda x: -x[0])
        return [Hit(round(s, 2), c["doc_id"], c["doc"], c["chunk"], c["page"], c["section"], c["text"])
                for s, c in scored[:k]]
