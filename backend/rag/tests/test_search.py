import pytest

from rag.eval import CASES, library_index, rank
from rag.search import Index, tokens


def test_tokens_fold_datasheet_spelling():
    assert tokens("What's the temperature coefficient on our 400W panel?") == ["temp", "coeff", "400", "w", "module"]
    assert tokens("SLC-400M") == ["slc", "400", "m"]
    assert tokens("binned binning bins") == ["bin", "bin", "bin"]
    assert tokens("VMPP (V)") == ["vmp", "v"]


def test_ranks_by_rare_terms():
    index = Index([
        {"doc_id": "a", "doc": "A", "chunk": 0, "page": 1, "section": None, "text": "module module module laminator"},
        {"doc_id": "b", "doc": "B", "chunk": 0, "page": 1, "section": None, "text": "module interlock"},
        {"doc_id": "c", "doc": "C", "chunk": 0, "page": 1, "section": None, "text": "module glass"},
    ])
    assert [h.doc_id for h in index.search("module interlock")] == ["b", "a", "c"]
    assert index.search("nothing matches") == []


@pytest.fixture(scope="module")
def index():
    return library_index()


def test_the_plans_example_question(index):
    hits = index.search("What's the temperature coefficient on our 400W panel?", 3)
    assert any(h.doc_id == "slc-400m" and "-0.34" in h.text for h in hits)


def test_retrieval_eval(index):
    """Guards the numbers in the README. One known miss: 'binned after the flash test'
    shares more words with the re-test section than with the binning table. 'Our 400W panel'
    ranks 3rd: eight Hounen sheets also print 'Temperature coefficient of Pmax'."""
    ranks = [rank(index, *case) for case in CASES]
    assert sum(r == 1 for r in ranks if r) >= 10
    assert sum(r <= 3 for r in ranks if r) >= 12
