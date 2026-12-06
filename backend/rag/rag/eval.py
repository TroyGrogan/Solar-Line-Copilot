"""Retrieval eval: questions the agent will be asked, and the chunk that answers each.

    python -m rag.eval

A question counts as found at rank r if a chunk of the right document containing
the answer text is r-th in the results.
"""

from .documents import load_library
from .search import Index

CASES = [
    # (question, document, text the answering chunk contains)
    ("What's the temperature coefficient on our 400W panel?", "slc-400m", "Temperature coefficient of Pmax"),
    ("What is the Voc of the SLC-400M?", "slc-400m", "Open circuit voltage, Voc"),
    ("Temperature coefficient of Pmax for the Tesla panel", "tesla-tsp-415-420", "Temperature Coefficient of Pmax"),
    ("REC Alpha open circuit voltage", "rec-alpha-pure-rx", "Open Circuit Voltage - VOC"),
    ("What are the platen temperature limits on the laminator?", "sop-lam-002", "between 145 and 150"),
    ("What happens when the laminator interlock trips?", "sop-lam-002", "152.5"),
    ("What does fault code 3 mean on LAM-01?", "sop-lam-002", "Platen over-temperature interlock"),
    ("Which modules get held after a platen alert?", "sop-lam-002", "HOLD-LAM"),
    ("How are modules binned after the flash test?", "sop-ivt-001", "404.9"),
    ("When does the reject rate alert fire?", "sop-ivt-001", "5% or more"),
    ("Does the tracker support Modbus TCP?", "gamechange-genius-tracker-1p", "Modbus TCP"),
    ("Bifaciality of the Canadian Solar module", "csi-topbihiku7", "Bifaciality"),
    ("How often is the IV tester calibrated?", "sop-ivt-001", "golden reference"),
    ("Tesla panel warranty degradation", "tesla-tsp-415-420", "degradation"),
]


def library_index() -> Index:
    return Index([{"doc_id": d.id, "doc": d.title, "chunk": c.n, "page": c.page, "section": c.section, "text": c.text}
                  for d in load_library() for c in d.chunks])


def rank(index: Index, question: str, doc_id: str, text: str, k: int = 10) -> int | None:
    """1-based rank of the first answering chunk in the top k, or None."""
    return next((i for i, h in enumerate(index.search(question, k), 1) if h.doc_id == doc_id and text in h.text), None)


def main() -> None:
    index = library_index()
    ranks = [rank(index, q, d, t) for q, d, t in CASES]
    for (q, _, _), r in zip(CASES, ranks):
        print(f"{r or '-':>3}  {q}")
    n = len(CASES)
    print(f"\n{len(index.chunks)} chunks · hit@1 {sum(r == 1 for r in ranks)}/{n} · "
          f"hit@3 {sum(bool(r) and r <= 3 for r in ranks)}/{n} · "
          f"MRR {sum(1 / r for r in ranks if r) / n:.2f}")


if __name__ == "__main__":
    main()
