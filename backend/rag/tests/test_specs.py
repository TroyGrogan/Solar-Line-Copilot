"""Extracted specs against the values printed on each datasheet."""

import pytest

from rag.documents import load_library
from rag.specs import extract


@pytest.fixture(scope="module")
def specs():
    return {d.id: {(s.model, s.param): s for s in extract(d.parts)} for d in load_library() if d.type == "datasheet"}


@pytest.mark.parametrize("doc, model, param, value", [
    # Temperature coefficients, one per sheet
    ("slc-400m", "", "tc_pmax", -0.34), ("slc-400m", "", "tc_voc", -0.25), ("slc-400m", "", "tc_isc", 0.045),
    ("tesla-tsp-415-420", "", "tc_pmax", -0.34), ("tesla-tsp-415-420", "", "tc_voc", -0.27), ("tesla-tsp-415-420", "", "tc_isc", 0.04),
    ("csi-topbihiku7", "", "tc_pmax", -0.29), ("csi-topbihiku7", "", "tc_voc", -0.25), ("csi-topbihiku7", "", "tc_isc", 0.05),
    # Markdown table
    ("slc-400m", "400 W", "pmax", 400), ("slc-400m", "400 W", "voc", 37.10), ("slc-400m", "400 W", "isc", 13.65),
    # Label rows: one column per power class
    ("tesla-tsp-415-420", "TSP-415", "voc", 40.92), ("tesla-tsp-415-420", "TSP-420", "isc", 13.03),
    ("tesla-tsp-415-420", "TSP-420", "vmp", 34.29), ("tesla-tsp-415-420", "TSP-415", "efficiency", 20.3),
    # Model rows: voltages and currents told apart by size
    ("csi-topbihiku7", "CS7N-685TB-AG", "pmax", 685), ("csi-topbihiku7", "CS7N-685TB-AG", "vmp", 39.4),
    ("csi-topbihiku7", "CS7N-685TB-AG", "voc", 47.3), ("csi-topbihiku7", "CS7N-685TB-AG", "imp", 17.39),
    ("csi-topbihiku7", "CS7N-715TB-AG", "isc", 18.64),
])
def test_value(specs, doc, model, param, value):
    assert specs[doc][(model, param)].value == pytest.approx(value)


def test_power_classes(specs):
    def models(doc):
        return sorted({m for m, p in specs[doc] if p == "pmax"})
    assert models("tesla-tsp-415-420") == ["TSP-415", "TSP-420"]
    assert len(models("csi-topbihiku7")) == 7


def test_stc_table_wins_over_nmot(specs):
    # The sheet prints an NMOT table after the STC one, with the same models.
    assert specs["csi-topbihiku7"][("CS7N-685TB-AG", "pmax")].value == 685  # NMOT: 518


def test_evidence_is_the_source_line(specs):
    s = specs["tesla-tsp-415-420"][("", "tc_pmax")]
    assert s.page == 2 and "-0.34%" in s.evidence
    s = specs["slc-400m"][("400 W", "voc")]
    assert s.section == "Electrical data (STC)" and "37.10" in s.evidence


def test_a_tracker_has_no_module_specs(specs):
    assert specs["gamechange-genius-tracker-1p"] == {}


# Hounen Solar sheets are read by OCR. STC values as printed, checked by eye against the page images.
PRINTED = {
    "hnm7-uhldd144": ("HNM7-UHLDD144-{}/M", [565, 570, 575, 580, 585], {
        "vmp": [42.20, 42.40, 42.60, 42.80, 43.00], "imp": [13.39, 13.45, 13.50, 13.56, 13.61],
        "voc": [50.90, 51.10, 51.30, 51.50, 51.70], "isc": [14.17, 14.23, 14.29, 14.35, 14.41]}),
    "hnm7-uhldd156": ("HNM7-UHLDD156-{}/M", [610, 615, 620, 625, 630], {
        "vmp": [45.70, 45.90, 46.10, 46.30, 46.50], "imp": [13.35, 13.40, 13.45, 13.50, 13.55],
        "voc": [50.10, 55.30, 55.50, 55.70, 55.90], "isc": [14.11, 14.16, 14.21, 14.26, 14.31]}),
    "hnm8-tpldd132": ("HNM8-TPLDD132-{}/M", [650, 655, 660, 665, 670], {
        "vmp": [37.70, 37.90, 38.10, 38.30, 38.50], "imp": [17.25, 17.29, 17.33, 17.37, 17.41],
        "voc": [45.20, 45.40, 45.60, 45.80, 46.00], "isc": [18.27, 18.32, 18.37, 18.42, 18.47]}),
    "hnm7-shdb144": ("HNM7-SHDB144-{}/M", [535, 540, 545, 550, 555, 560], {
        "vmp": [41.30, 41.50, 41.70, 41.90, 42.10, 42.30], "imp": [12.96, 13.02, 13.07, 13.13, 13.19, 13.24],
        "voc": [49.60, 49.80, 50.00, 50.20, 50.40, 50.60], "isc": [13.71, 13.77, 13.83, 13.89, 13.95, 14.01]}),
}


def test_ocr_never_keeps_a_wrong_value(specs):
    """A value OCR can't confirm is dropped, never kept wrong. Each reading alone misreads some of these."""
    kept = 0
    for doc, (name, watts, rows) in PRINTED.items():
        for param, values in [("pmax", watts)] + list(rows.items()):
            for w, value in zip(watts, values):
                if s := specs[doc].get((name.format(w), param)):
                    assert s.value == pytest.approx(value), (doc, w, param)
                    kept += 1
    assert kept >= 85  # of 132: 91 survive both readings


def test_ocr_drops_a_misprint(specs):
    # The sheet prints STC Voc 50.10 V for the 610 W class, below its NMOT 52.00 V: impossible, so not kept.
    assert ("HNM7-UHLDD156-610/M", "voc") not in specs["hnm7-uhldd156"]


def test_ocr_coefficients(specs):
    tc = {p: specs["hnm7-uhldd144"][("", p)].value for p in ("tc_pmax", "tc_voc", "tc_isc")}
    assert tc == {"tc_pmax": -0.30, "tc_voc": -0.25, "tc_isc": 0.046}
