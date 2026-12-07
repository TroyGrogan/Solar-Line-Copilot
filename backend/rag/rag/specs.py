"""Pull key electrical specs out of datasheet text, each with the line it came from.

Rules, not a model: a datasheet states these values in a few fixed shapes, and a
rule that misses says nothing rather than guessing. Every value is checked against
what's physically plausible for a crystalline module before it's kept.

Three shapes cover the library:
  label rows     "Open Circuit Voltage - VOC (V) 65.7 65.7 65.7 ..."   one column per power class,
                 or two (STC, NMOT) when a "STC/NMOT" row says so
  model rows     "CS7N-685TB-AG 685 W 39.4 V 17.39 A 47.3 V 18.34 A 22.1%"
  coefficients   "Temperature Coefficient (Pmax) -0.29 % / °C"         one per datasheet
The first occurrence wins, so STC tables (always printed first) beat NMOT ones.
For a page read by OCR, a value is kept only if the page's second reading gives it too.
"""

import re
from dataclasses import dataclass

from .documents import Part

UNITS = {"pmax": "W", "vmp": "V", "imp": "A", "voc": "V", "isc": "A", "efficiency": "%",
         "tc_pmax": "%/°C", "tc_voc": "%/°C", "tc_isc": "%/°C"}
PLAUSIBLE = {"pmax": (100, 1000), "vmp": (10, 100), "imp": (1, 25), "voc": (10, 100), "isc": (1, 25),
             "efficiency": (10, 30), "tc_pmax": (-1, 0), "tc_voc": (-1, 0), "tc_isc": (0, 0.2)}
ALL_MODELS = ""  # a temperature coefficient applies to every power class on the sheet

# Row labels. Vmp/Imp come before Pmax: "Max Power Voltage, Vmp" must not read as Pmax.
LABELS = [
    ("vmp", r"\bv\s?mpp?\b"),
    ("imp", r"\bi\s?mpp?\b"),
    ("pmax", r"\bp\s?max\b"),
    ("voc", r"\bvoc\b"),
    ("isc", r"\bisc\b"),
    ("efficiency", r"\befficiency\b"),
]
NUMBER = r"[-+−]?\d+(?:\.\d+)?"
CELL = r"[-+−]?\d[\d.,]*+"  # a table cell as printed or as OCR read it ("464.", "39,90"); possessive, or long digit runs backtrack forever
# A label, then only numbers (with optional unit or ≥) to the end of the line.
LABEL_ROW = re.compile(rf"^(?P<label>[^\d|]*?(?:\([^)]*\))?)\s*\|?\s*(?P<values>(?:≥?\s*{CELL}\s*(?:W|V|A|%)?\s*)+)$")
MODEL_ROW = re.compile(rf"^(?P<model>[A-Z]{{2,}}[A-Z0-9]*-[A-Z0-9-]+)\s+(?P<values>(?:{NUMBER}\s*(?:W|V|A|%)\s*){{5,}})$")
MODEL_NAMES = re.compile(r"^(?:model(?: number)?|module type)\s+(.+)$", re.I)
STC_NMOT = re.compile(r"^STC\s*/\s*NMOT\b", re.I)  # each power class has an STC and an NMOT column
COEFF = re.compile(r"([-+−]?\d+(?:[.,]\d+)?)\s*%\s*/\s*[°'’]?\s*C")  # OCR reads "°" as "'" or not at all


@dataclass
class Spec:
    model: str
    param: str
    value: float
    unit: str
    page: int | None
    section: str | None
    evidence: str


def _num(s: str) -> float:
    return float(s.replace("−", "-").replace(",", "."))


def _cell(s: str) -> float | None:
    """A cell's number, or None if it's malformed: it still holds its column."""
    return _num(s) if re.fullmatch(r"[-+−]?\d+(?:[.,]\d+)?", s) else None


def _plausible(param: str, value: float | None) -> bool:
    lo, hi = PLAUSIBLE[param]
    return value is not None and lo <= value <= hi


def coefficients(parts: list[Part]) -> list[Spec]:
    """Each %/°C value, named by the nearest Pmax/Voc/Isc before it on its line."""
    found = {}
    for part in parts:
        for line in part.lines:
            start = 0
            for m in COEFF.finditer(line):
                before = line[start:m.start()].lower()
                start = m.end()
                hits = [(before.rfind(word), key) for key, word in (("tc_pmax", "pmax"), ("tc_voc", "voc"), ("tc_isc", "isc"))]
                pos, param = max(hits)
                value = _num(m.group(1))
                if pos >= 0 and param not in found and _plausible(param, value):
                    found[param] = Spec(ALL_MODELS, param, value, UNITS[param], part.page, part.section, line)
    return list(found.values())


def _param(label: str) -> str | None:
    label = label.lower()
    if "tolerance" in label or "coeff" in label:
        return None
    return next((key for key, pattern in LABELS if re.search(pattern, label)), None)


def label_rows(parts: list[Part]) -> list[Spec]:
    """Tables with one column per power class. The Pmax row says how many classes there are."""
    rows, names, paired = {}, None, False
    for part in parts:
        for line in part.lines:
            if names is None and (m := MODEL_NAMES.match(line)):
                names = [n for n in (re.sub(r"^\W+|\W+$", "", n) for n in m.group(1).split()) if n]  # OCR strays: "~=HNM7-…", ">"
            paired = paired or bool(STC_NMOT.match(line))
            m = LABEL_ROW.match(line)
            if not m or not (param := _param(m.group("label"))) or param in rows:
                continue
            values = [_cell(v) for v in re.findall(CELL, m.group("values"))]
            rows[param] = (values, part, line)
    if "pmax" not in rows:
        return []
    pmax = rows["pmax"][0][::2] if paired else rows["pmax"][0]
    n = next((i for i, v in enumerate(pmax) if not _plausible("pmax", v)), len(pmax))  # a sheet may pad with "0 0 0 0"
    if not n:
        return []
    models = names if names and len(names) == n else [f"{v:g} W" for v in pmax[:n]]
    specs = []
    for param, (values, part, line) in rows.items():
        if paired:  # STC values are every other column; a row printed for STC only has one per class
            if len(values) == 2 * n:
                # NMOT (less light, hotter cells) is always below STC; a row that says otherwise has a misprint
                values = [stc if nmot is None or stc is None or stc > nmot else None
                          for stc, nmot in zip(values[::2], values[1::2])]
            elif len(values) != n:
                continue  # a number lost or split: the columns no longer line up
        if len(values) < n:
            continue
        for model, value in zip(models, values[:n]):
            if _plausible(param, value):
                specs.append(Spec(model, param, value, UNITS[param], part.page, part.section, line))
    return specs


def model_rows(parts: list[Part]) -> list[Spec]:
    """One row per model, values tagged by unit. Of two voltages the larger is Voc (open circuit
    always exceeds the max-power point); of two currents the larger is Isc."""
    specs, seen = [], set()
    for part in parts:
        for line in part.lines:
            m = MODEL_ROW.match(line)
            if not m or m.group("model") in seen:
                continue
            by_unit = {}
            for value, unit in re.findall(rf"({NUMBER})\s*(W|V|A|%)", m.group("values")):
                by_unit.setdefault(unit, []).append(_num(value))
            if len(by_unit.get("W", [])) != 1 or len(by_unit.get("V", [])) != 2 or len(by_unit.get("A", [])) != 2:
                continue
            values = {"pmax": by_unit["W"][0], "vmp": min(by_unit["V"]), "voc": max(by_unit["V"]),
                      "imp": min(by_unit["A"]), "isc": max(by_unit["A"])}
            if len(by_unit.get("%", [])) == 1:
                values["efficiency"] = by_unit["%"][0]
            seen.add(m.group("model"))
            specs += [Spec(m.group("model"), p, v, UNITS[p], part.page, part.section, line)
                      for p, v in values.items() if _plausible(p, v)]
    return specs


def _extract(parts: list[Part]) -> list[Spec]:
    return coefficients(parts) + (model_rows(parts) or label_rows(parts))


def extract(parts: list[Part]) -> list[Spec]:
    specs = _extract(parts)
    if any(p.second_reading for p in parts):  # read by OCR: keep what the second reading confirms
        check = _extract([Part(p.page, p.section, p.second_reading or p.lines) for p in parts])
        confirmed = {(s.model, s.param, s.value) for s in check}
        specs = [s for s in specs if (s.model, s.param, s.value) in confirmed]
    return specs
