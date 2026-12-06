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
    ("rec-alpha-pure-rx", "", "tc_pmax", -0.24), ("rec-alpha-pure-rx", "", "tc_voc", -0.24), ("rec-alpha-pure-rx", "", "tc_isc", 0.04),
    ("tesla-tsp-415-420", "", "tc_pmax", -0.34), ("tesla-tsp-415-420", "", "tc_voc", -0.27), ("tesla-tsp-415-420", "", "tc_isc", 0.04),
    ("csi-topbihiku7", "", "tc_pmax", -0.29), ("csi-topbihiku7", "", "tc_voc", -0.25), ("csi-topbihiku7", "", "tc_isc", 0.05),
    # Markdown table
    ("slc-400m", "400 W", "pmax", 400), ("slc-400m", "400 W", "voc", 37.10), ("slc-400m", "400 W", "isc", 13.65),
    # Label rows: one column per power class, padded with zeros on the REC sheet
    ("rec-alpha-pure-rx", "460 W", "voc", 65.7), ("rec-alpha-pure-rx", "485 W", "isc", 9.11),
    ("rec-alpha-pure-rx", "485 W", "efficiency", 23.3),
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
    assert models("rec-alpha-pure-rx") == ["460 W", "465 W", "470 W", "475 W", "480 W", "485 W"]
    assert models("tesla-tsp-415-420") == ["TSP-415", "TSP-420"]
    assert len(models("csi-topbihiku7")) == 7


def test_stc_table_wins_over_nmot(specs):
    # Both sheets print an NMOT table after the STC one, with the same row labels or models.
    assert specs["rec-alpha-pure-rx"][("460 W", "voc")].value == 65.7  # NMOT: 61.9
    assert specs["csi-topbihiku7"][("CS7N-685TB-AG", "pmax")].value == 685  # NMOT: 518


def test_evidence_is_the_source_line(specs):
    s = specs["tesla-tsp-415-420"][("", "tc_pmax")]
    assert s.page == 2 and "-0.34%" in s.evidence
    s = specs["slc-400m"][("400 W", "voc")]
    assert s.section == "Electrical data (STC)" and "37.10" in s.evidence


def test_a_tracker_has_no_module_specs(specs):
    assert specs["gamechange-genius-tracker-1p"] == {}
