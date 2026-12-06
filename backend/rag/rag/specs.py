"""Pull key electrical specs out of datasheet text, each with the line it came from.

Rules, not a model: a datasheet states these values in a few fixed shapes, and a
rule that misses says nothing rather than guessing. Every value is checked against
what's physically plausible for a crystalline module before it's kept.

Three shapes cover the library:
  label rows     "Open Circuit Voltage - VOC (V) 65.7 65.7 65.7 ..."   one column per power class
  model rows     "CS7N-685TB-AG 685 W 39.4 V 17.39 A 47.3 V 18.34 A 22.1%"
  coefficients   "Temperature Coefficient (Pmax) -0.29 % / °C"         one per datasheet
The first occurrence wins, so STC tables (always printed first) beat NMOT ones.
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
# A label, then only numbers (with optional unit or ≥) to the end of the line.
LABEL_ROW = re.compile(rf"^(?P<label>[^\d|]*?(?:\([^)]*\))?)\s*\|?\s*(?P<values>(?:≥?\s*{NUMBER}\s*(?:W|V|A|%)?\s*)+)$")
MODEL_ROW = re.compile(rf"^(?P<model>[A-Z]{{2,}}[A-Z0-9]*-[A-Z0-9-]+)\s+(?P<values>(?:{NUMBER}\s*(?:W|V|A|%)\s*){{5,}})$")
MODEL_NAMES = re.compile(r"^model(?: number)?\s+(.+)$", re.I)
COEFF = re.compile(rf"({NUMBER})\s*%\s*/\s*°?\s*C")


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
    return float(s.replace("−", "-"))


def _plausible(param: str, value: float) -> bool:
    lo, hi = PLAUSIBLE[param]
    return lo <= value <= hi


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
    rows, names = {}, None
    for part in parts:
        for line in part.lines:
            if names is None and (m := MODEL_NAMES.match(line)):
                names = m.group(1).split()
            m = LABEL_ROW.match(line)
            if not m or not (param := _param(m.group("label"))) or param in rows:
                continue
            values = [_num(v) for v in re.findall(NUMBER, m.group("values"))]
            rows[param] = (values, part, line)
    if "pmax" not in rows:
        return []
    pmax = rows["pmax"][0]
    n = next((i for i, v in enumerate(pmax) if not _plausible("pmax", v)), len(pmax))  # REC pads with "0 0 0 0"
    if not n:
        return []
    models = names if names and len(names) == n else [f"{v:g} W" for v in pmax[:n]]
    specs = []
    for param, (values, part, line) in rows.items():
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


def extract(parts: list[Part]) -> list[Spec]:
    return coefficients(parts) + (model_rows(parts) or label_rows(parts))
