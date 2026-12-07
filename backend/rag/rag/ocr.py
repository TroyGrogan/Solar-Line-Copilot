"""Text for PDFs whose words are drawn as shapes, not stored as text: read by OCR, kept in a cache.

Each page is read twice with Tesseract, from two differently prepared images, so the two readings
make different mistakes. The first reading is the page's text; spec extraction keeps only the
values both readings agree on, since OCR's typical slip (a thin "1" read as "4") yields a number
that is wrong but still plausible. Checked by hand against 100 printed values on two sheets, each
reading alone got 4–6 wrong; they never agreed on a wrong one.

The readings are saved in sources/ocr/<hash of the PDF>.json and committed, so ingestion,
Docker and CI never run OCR. Only a new or changed scanned PDF needs it, and then:
    brew install tesseract   (or apt install tesseract-ocr)
    pip install pypdfium2 pillow
"""

import hashlib
import io
import json
import subprocess
from pathlib import Path

# (dpi, black/white threshold or None for grayscale, Tesseract page segmentation mode)
READINGS = ((400, None, "3"),   # automatic layout: the best text alone
            (500, 180, "6"))    # sharper, binarized, one uniform block: different errors


def readings(path: Path, cache: Path) -> dict[int, tuple[str, str]]:
    """Two OCR readings of each page, by 1-based page number."""
    file = cache / f"{hashlib.sha256(path.read_bytes()).hexdigest()[:16]}.json"
    if not file.exists():
        cache.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps({"source": path.name, "readings": READINGS, "pages": _ocr(path)},
                                   ensure_ascii=False, indent=1) + "\n")
    return {int(n): tuple(texts) for n, texts in json.loads(file.read_text())["pages"].items()}


def _ocr(path: Path) -> dict[str, list[str]]:
    try:
        import pypdfium2
    except ImportError:
        raise SystemExit(f"{path.name} needs OCR and has no cached reading: pip install pypdfium2 pillow, "
                         "install tesseract, and run ingestion again") from None
    pages = {}
    for n, page in enumerate(pypdfium2.PdfDocument(path), 1):
        pages[str(n)] = [_read(page, *reading) for reading in READINGS]
    return pages


def _read(page, dpi: int, threshold: int | None, mode: str) -> str:
    image = page.render(scale=dpi / 72, grayscale=True).to_pil()
    if threshold:
        image = image.point(lambda p: 255 if p > threshold else 0)
    png = io.BytesIO()
    image.save(png, "PNG")
    return subprocess.run(["tesseract", "stdin", "stdout", "--psm", mode], input=png.getvalue(),
                          capture_output=True, check=True).stdout.decode()
