# RAG: datasheets and SOPs

Loads the document library into PostgreSQL: 14 documents (110 chunks, 297 specs), 8 of them read by OCR. Each document is cut into chunks for retrieval, and its key electrical specs (Pmax, Voc, Isc, Vmp, Imp, efficiency, temperature coefficients) go into a SQL table with the line each value came from. The API's Documents screen and the agent's `search_docs` tool read from here.

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m rag.ingest --db postgresql://solar:solar@localhost:5432/solar_line
.venv/bin/python -m rag.eval     # retrieval eval, no database needed
```

`rag.ingest` replaces the whole library in one transaction, so run it again whenever `sources/` or the repository's `Solar Datasheets/` folder changes. In Docker the `rag` service runs it once at startup.

## The library

`sources/catalog.toml` lists every document: its file, type, origin, for a PDF that holds several documents its page range, and `ocr = true` for a PDF to be read by OCR. Only what's listed is ingested. Internal documents live in `sources/internal/`; public datasheet PDFs are read from the repository's `Solar Datasheets/` folder (in Docker, a second build context copied to `DATASHEETS_DIR`).

| Document | Origin | Chunks | Specs |
|---|---|---|---|
| SLC-400M datasheet | internal: the line's product, written for this plant | 6 | 9 |
| SOP-LAM-002 Laminator operation | internal | 10 | – |
| SOP-IVT-001 IV test and binning | internal | 8 | – |
| Tesla TSP-415/420 | public datasheet (PDF, encrypted) | 6 | 15 (2 models) |
| Canadian Solar TOPBiHiKu7 CS7N-TB-AG | public datasheet (PDF pages 2–3) | 9 | 45 (7 models) |
| GameChange Genius Tracker 1P | public datasheet (PDF pages 5–6) | 10 | – (a tracker, not a module) |
| Hounen Solar HNM7-SHDB108 | public datasheet (PDF, OCR) | 7 | 33 (6 models) |
| Hounen Solar HNM7-SHDB144 | public datasheet (PDF, OCR) | 8 | 31 (6 models) |
| Hounen Solar HNM7-SHLDD156 | public datasheet (PDF, OCR) | 8 | 36 (6 models) |
| Hounen Solar HNM7-UHLDD108 | public datasheet (PDF, OCR) | 8 | 32 (5 models) |
| Hounen Solar HNM7-UHLDD144 | public datasheet (PDF, OCR) | 7 | 30 (5 models) |
| Hounen Solar HNM7-UHLDD156 | public datasheet (PDF, OCR) | 8 | 30 (5 models) |
| Hounen Solar HNM8-TPLDD132 | public datasheet (PDF, OCR) | 7 | 33 (5 models) |
| Hounen Solar HNM8-GPLDD132 | public datasheet (PDF, OCR) | 8 | 3 (coefficients only: one reading lost the Pmax row) |
| **Total: 14 documents** | | **110** | **297** |

Every PDF here is 2 pages after page ranges are applied. A Hounen "model" counts if any of its values survived OCR. Of the 38 Hounen models, 18 have all six table values (Pmax, Vmp, Imp, Voc, Isc, efficiency) and 20 are missing some that the two readings didn't agree on (see OCR below).

The SLC-400M and the SOPs describe the simulated plant, so their numbers match the simulator: platen limits 145–150 °C, the 152.5 °C interlock, the 400 W reject line. That lets the agent join line data with documents, for example an alert on LAM-01 with SOP-LAM-002 §5.

## Chunking

- A **PDF** is read page by page (`pypdf`). Lines with no word of 2+ letters are dropped: chart axis ticks and drawing dimensions such as `1805±2`. Pages with fewer than 10 words left (cover pages) are skipped.
- A PDF marked `ocr = true` in the catalog is read by OCR instead (see below), for sheets whose text is drawn as shapes. OCR's stray marks (`=`, `—`, `~`) are stripped off the front of words.
- **Markdown** is read section by section, and table rows become `cell | cell` lines.
- A chunk stays inside one page or section, never splits a line, and holds up to 120 words. In a datasheet a line is usually one table row, so a row is never cut from its label.
- Each chunk keeps its page (PDF) or section heading (markdown) for citations.

## Retrieval

BM25 (k1 = 1.2, b = 0.75) over all chunks, built in memory. The API rebuilds it when the library is re-ingested. Each chunk is indexed together with its document title and section, so "SLC-400M" or "laminator" in a question finds chunks that never repeat the name.

The tokenizer handles datasheet spelling:
- `400W` splits into `400 w`, and `SLC-400M` into `slc 400 m`. An irradiance (`400 W/m²`, or OCR's `400 Wim`) becomes `400 irradiance`, so it doesn't match a 400 W module.
- Spellings are unified: temperature → temp, coefficient → coeff, VMPP → vmp, panel → module, watts → w.
- Endings are folded: binned, binning and bins all match bin.
- Contractions and filler words are dropped.

**Why BM25 and not embeddings:** questions about datasheets turn on exact tokens (Voc, Pmax, 400 W, SOP numbers, fault code 3). Keyword ranking matches those exactly, while embeddings tend to blur them ("400 W" and "415 W" look alike). The library is 110 chunks: building the index takes about 8 ms and a query under 0.1 ms, with no model or vector store. The next step for a larger library would be hybrid: BM25 plus pgvector embeddings, merged with reciprocal rank fusion. The eval below is how to tell whether that helps.

### Eval

`rag/eval.py` holds 13 questions the copilot should handle, each paired with the text the answering chunk must contain. A question counts only if the right chunk ranks, not just the right document.

| | |
|---|---|
| hit@1 | 10 / 13 |
| hit@3 | 12 / 13 |
| MRR | 0.84 |

The miss is "How are modules binned after the flash test?" The binning table ranks 8th: the question shares more words with the re-test section ("modules", "test") than with the table it asks about. Embeddings would likely catch it, and it's the case to try first in a hybrid setup. "What's the temperature coefficient on our 400W panel?" ranks 3rd: the eight Hounen sheets also print "Temperature coefficient of Pmax", and "our" carries no weight in keyword search. Naming the product ("SLC-400M") puts it first. `tests/test_search.py` holds these numbers as a floor, so a change that makes retrieval worse fails CI.

## Spec extraction

Rules, not a model: a datasheet states these values in a few fixed shapes, and a rule that misses says nothing rather than guessing. Each value must be physically plausible (Voc 10–100 V, temperature coefficient of Pmax between −1 and 0 %/°C, and so on) and is stored with its page or section and the exact source line.

| Shape | Example | How |
|---|---|---|
| Label rows | `Open Circuit Voltage - VOC (V) 65.7 65.7 65.7 …` | One column per power class. The Pmax row's leading run of plausible watts sets how many there are, which ignores any `0 0 0 0` padding. A `Model Number` or `Module Type` row names the columns. After a `STC/NMOT` row each class has two columns: the STC value is kept only if it exceeds the NMOT one (less light and hotter cells always mean lower values), which catches misprints such as HNM7-UHLDD156's STC Voc of 50.10 V against NMOT 52.00 V. A malformed cell (`464.`) keeps its column but gives no value. |
| Model rows | `CS7N-685TB-AG 685 W 39.4 V 17.39 A 47.3 V 18.34 A 22.1%` | Values are tagged by unit. Of the two voltages the larger is Voc, because open-circuit voltage always exceeds the max-power point; of the two currents the larger is Isc. |
| Coefficients | `Temperature Coefficient (Pmax) -0.29 % / °C` | Each `%/°C` value is named by the nearest Pmax, Voc or Isc before it on its line. One set per sheet (`model = ''`). |

STC tables come before NMOT tables on every sheet, so the first value found wins. `tests/test_specs.py` checks 21 values against the text-based datasheets. For four Hounen sheets (UHLDD144, UHLDD156, TPLDD132, SHDB144) it holds the 105 STC values of Pmax, Vmp, Imp, Voc and Isc, checked by eye against the page images. Every value extracted from those sheets must match, and at least 85 must be extracted (91 are today).

## OCR

The Hounen Solar sheets draw their text as vector shapes, so `pypdf` finds no text (or only labels with no numbers). `rag/ocr.py` renders each page with `pypdfium2` and reads it with Tesseract, **twice**, from differently prepared images: 400 dpi grayscale with automatic layout, and 500 dpi black-and-white as one uniform block. The first reading is the page's text for chunks. A spec is kept only if both readings produce it: the same model, parameter and value.

Why two: in this font a thin "1" is often read as "4", which gives a value that is wrong but still plausible (14.44 A for 14.41 A). The settings were picked against 100 hand-checked cells (STC and NMOT) on UHLDD144 and UHLDD156. The first reading got 5 wrong, 4 of them still plausible. The second got 6 wrong, all implausible or garbled. The two never agreed on a wrong value. Of the 105 values in the tests, 91 are kept and every one is correct. The other 14 are dropped, not guessed.

The readings are cached in `sources/ocr/<hash of the PDF>.json` and committed, so ingestion, Docker and CI never run OCR and need neither Tesseract nor `pypdfium2`. A new or changed scanned PDF does:

```bash
brew install tesseract              # or: apt install tesseract-ocr
.venv/bin/pip install pypdfium2 pillow
.venv/bin/python -m rag.eval        # any load of the library writes the missing readings (about 12 s a page)
```

## Tables

`documents`, `doc_chunks (doc_id, chunk, page, section, text)` and `doc_specs (doc_id, model, param, value, unit, page, section, evidence)` in `backend/db/schema.sql`.

## Tests

```bash
.venv/bin/pytest                                                                      # specs, OCR values and retrieval
TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest  # plus ingest
```

## The public PDFs

The PDFs in `Solar Datasheets/` are manufacturers' published datasheets, used here as test material. Committing them to a public repository redistributes them. To avoid that, add `Solar Datasheets/` to `.gitignore` and list where to download each one instead.
