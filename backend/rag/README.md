# RAG: datasheets and SOPs

Loads the document library into PostgreSQL. Each document is cut into chunks for retrieval, and its key electrical specs (Pmax, Voc, Isc, Vmp, Imp, efficiency, temperature coefficients) go into a SQL table with the line each value came from. The API's Documents screen and the agent's `search_docs` tool read from here.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m rag.ingest --db postgresql://solar:solar@localhost:5432/solar_line
.venv/bin/python -m rag.eval     # retrieval eval, no database needed
```

`rag.ingest` replaces the whole library in one transaction, so run it again whenever `sources/` changes. In Docker the `rag` service runs it once at startup.

## The library

`sources/catalog.toml` lists every document: its file, type, origin and, for a PDF that holds several documents, its page range.

| Document | Origin | Chunks | Specs |
|---|---|---|---|
| SLC-400M datasheet | internal: the line's product, written for this plant | 6 | 9 |
| SOP-LAM-002 Laminator operation | internal | 10 | – |
| SOP-IVT-001 IV test and binning | internal | 8 | – |
| REC Alpha Pure-RX | public datasheet (PDF) | 8 | 39 (6 power classes) |
| Tesla TSP-415/420 | public datasheet (PDF, encrypted) | 6 | 15 (2 models) |
| Canadian Solar TOPBiHiKu7 CS7N-TB-AG | public datasheet (PDF pages 2–3) | 9 | 45 (7 models) |
| GameChange Genius Tracker 1P | public datasheet (PDF pages 5–6) | 10 | – (a tracker, not a module) |

The SLC-400M and the SOPs describe the simulated plant, so their numbers match the simulator: platen limits 145–150 °C, the 152.5 °C interlock, the 400 W reject line. That lets the agent join line data with documents, for example an alert on LAM-01 with SOP-LAM-002 §5.

## Chunking

- A **PDF** is read page by page (`pypdf`). Lines with no word of 2+ letters are dropped: chart axis ticks and drawing dimensions such as `1805±2`. Pages with fewer than 10 words left (cover pages) are skipped.
- **Markdown** is read section by section, and table rows become `cell | cell` lines.
- A chunk stays inside one page or section, never splits a line, and holds up to 120 words. In a datasheet a line is usually one table row, so a row is never cut from its label.
- Each chunk keeps its page (PDF) or section heading (markdown) for citations.

## Retrieval

BM25 (k1 = 1.2, b = 0.75) over all chunks, built in memory. The API rebuilds it when the library is re-ingested. Each chunk is indexed together with its document title and section, so "SLC-400M" or "laminator" in a question finds chunks that never repeat the name.

The tokenizer handles datasheet spelling:
- `400W` splits into `400 w`, and `SLC-400M` into `slc 400 m`.
- Spellings are unified: temperature → temp, coefficient → coeff, VMPP → vmp, panel → module, watts → w.
- Endings are folded: binned, binning and bins all match bin.
- Contractions and filler words are dropped.

**Why BM25 and not embeddings:** questions about datasheets turn on exact tokens (Voc, Pmax, 400 W, SOP numbers, fault code 3). Keyword ranking matches those exactly, while embeddings tend to blur them ("400 W" and "415 W" look alike). The library is 57 chunks: building the index takes about 3 ms and a query well under 1 ms, with no model or vector store. The next step for a larger library would be hybrid: BM25 plus pgvector embeddings, merged with reciprocal rank fusion. The eval below is how to tell whether that helps.

### Eval

`rag/eval.py` holds 14 questions the copilot should handle, each paired with the text the answering chunk must contain. A question counts only if the right chunk ranks, not just the right document.

| | |
|---|---|
| hit@1 | 12 / 14 |
| hit@3 | 13 / 14 |
| MRR | 0.90 |

The miss is "How are modules binned after the flash test?" The binning table ranks 8th: the question shares more words with the re-test section ("modules", "test") than with the table it asks about. Embeddings would likely catch it, and it's the case to try first in a hybrid setup. `tests/test_search.py` holds these numbers as a floor, so a change that makes retrieval worse fails CI.

## Spec extraction

Rules, not a model: a datasheet states these values in a few fixed shapes, and a rule that misses says nothing rather than guessing. Each value must be physically plausible (Voc 10–100 V, temperature coefficient of Pmax between −1 and 0 %/°C, and so on) and is stored with its page or section and the exact source line.

| Shape | Example | How |
|---|---|---|
| Label rows | `Open Circuit Voltage - VOC (V) 65.7 65.7 65.7 …` | One column per power class. The Pmax row's leading run of plausible watts sets how many there are, which ignores the REC sheet's `0 0 0 0` padding. A `Model Number` row names the columns. |
| Model rows | `CS7N-685TB-AG 685 W 39.4 V 17.39 A 47.3 V 18.34 A 22.1%` | Values are tagged by unit. Of the two voltages the larger is Voc, because open-circuit voltage always exceeds the max-power point; of the two currents the larger is Isc. |
| Coefficients | `Temperature Coefficient (Pmax) -0.29 % / °C` | Each `%/°C` value is named by the nearest Pmax, Voc or Isc before it on its line. One set per sheet (`model = ''`). |

STC tables come before NMOT tables on every sheet, so the first value found wins. `tests/test_specs.py` checks 27 values against the printed datasheets.

## Tables

`documents`, `doc_chunks (doc_id, chunk, page, section, text)` and `doc_specs (doc_id, model, param, value, unit, page, section, evidence)` in `backend/db/schema.sql`.

## Tests

```bash
.venv/bin/pytest                                                                      # specs and retrieval
TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest  # plus ingest
```

## The public PDFs

The files in `sources/datasheets/` are manufacturers' published datasheets, used here as test material. Committing them to a public repository redistributes them. To avoid that, add `backend/rag/sources/datasheets/*.pdf` to `.gitignore` and list where to download each one instead.
