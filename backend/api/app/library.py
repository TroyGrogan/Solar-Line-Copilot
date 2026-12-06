"""The document library for the API, read from the tables rag.ingest fills."""

import psycopg
from psycopg.rows import dict_row

from rag.search import Index

# How each extracted parameter is shown, in display order.
PARAMS = {
    "pmax": ("Max power", "Pmax"),
    "voc": ("Open-circuit voltage", "Voc"),
    "isc": ("Short-circuit current", "Isc"),
    "vmp": ("Max-power voltage", "Vmp"),
    "imp": ("Max-power current", "Imp"),
    "efficiency": ("Module efficiency", "η"),
    "tc_pmax": ("Temp. coeff. of Pmax", "γ"),
    "tc_voc": ("Temp. coeff. of Voc", "β"),
    "tc_isc": ("Temp. coeff. of Isc", "α"),
}

_index: tuple[tuple, Index] | None = None  # (library version, index): rebuilt after a re-ingest


def documents(conn: psycopg.Connection) -> list[dict]:
    with conn.cursor(row_factory=dict_row) as cur:
        return cur.execute(
            "SELECT d.id, d.title, d.type, d.origin, d.pages, d.summary, count(c.chunk) AS chunks "
            "FROM documents d LEFT JOIN doc_chunks c ON c.doc_id = d.id "
            "GROUP BY d.id ORDER BY d.origin, d.type, d.title").fetchall()


def _fmt(param: str, v: float) -> str:
    return (f"{v:+g}" if param.startswith("tc_") else f"{v:g}").replace("-", "−")


def document(conn: psycopg.Connection, doc_id: str) -> dict | None:
    """The document with its specs, one row per parameter: a range when the sheet has several power classes."""
    doc = next((d for d in documents(conn) if d["id"] == doc_id), None)
    if doc is None:
        return None
    with conn.cursor(row_factory=dict_row) as cur:
        rows = cur.execute(
            "SELECT param, unit, min(value) AS lo, max(value) AS hi, count(*) AS models, "
            "min(page) AS page, min(section) AS section "
            "FROM doc_specs WHERE doc_id = %s GROUP BY param, unit", (doc_id,)).fetchall()
    specs = []
    for r in sorted(rows, key=lambda r: list(PARAMS).index(r["param"])):
        name, symbol = PARAMS[r["param"]]
        value = _fmt(r["param"], r["lo"]) if r["lo"] == r["hi"] else f"{_fmt(r['param'], r['lo'])}–{_fmt(r['param'], r['hi'])}"
        source = f"p.{r['page']}" if r["page"] else r["section"]
        if r["models"] > 1:
            source += f" · {r['models']} models"
        specs.append({"param": name, "symbol": symbol, "value": value, "unit": r["unit"], "source": source})
    return {**doc, "specs": specs}


def index(conn: psycopg.Connection) -> Index:
    global _index
    version = conn.execute("SELECT count(*), max(ingested_at) FROM documents").fetchone()
    if _index is None or _index[0] != version:
        with conn.cursor(row_factory=dict_row) as cur:
            chunks = cur.execute(
                "SELECT c.doc_id, d.title AS doc, c.chunk, c.page, c.section, c.text "
                "FROM doc_chunks c JOIN documents d ON d.id = c.doc_id ORDER BY c.doc_id, c.chunk").fetchall()
        _index = (version, Index(chunks))
    return _index[1]


def search(conn: psycopg.Connection, q: str, k: int) -> dict:
    idx = index(conn)
    return {"query": q, "total_chunks": len(idx.chunks), "results": [vars(h) for h in idx.search(q, k)]}
