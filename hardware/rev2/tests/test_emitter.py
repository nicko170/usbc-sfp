"""Task 3: emitter round-trip. Reference: kicad-cli's own netlist export of what we wrote."""
import pytest

import emitter
import passives
from conftest import kicad_cli
from netlist_model import Part, Sheet
from kinetlist import read_netlist


def _toy():
    return Sheet("toy", [
        Part("R1", "Device:R", "10k", passives.fields("R", "10k", "0402"), {"1": "VBUS", "2": "SIG"}),
        Part("C1", "Device:C", "100n", passives.fields("C", "100n", "0402"), {"1": "SIG", "2": "GND"}),
        Part("U1", "usbc_sfp:USBLC6-2SC6", "USBLC6-2SC6", {},
             {"1": "SIG", "2": "GND", "3": "D2", "4": "D2", "5": "VBUS", "6": "NC"}),
    ])


def test_roundtrip_netlist(tmp_path):
    sh = _toy()
    for f in ("sym-lib-table", "fp-lib-table"):
        (tmp_path / f).write_text((emitter.HW / f).read_text().replace("${KIPRJMOD}", str(emitter.HW)))
    emitter.write_sheet(sh, tmp_path / "toy.kicad_sch")
    kicad_cli("sch", "export", "netlist", "--format", "kicadsexpr", "-o", tmp_path / "toy.net",
              tmp_path / "toy.kicad_sch")
    got = read_netlist(tmp_path / "toy.net")
    want = {n: m for n, m in sh.nets().items()}
    got_named = {n: m for n, m in got.items() if not n.startswith("unconnected-")}
    assert got_named == want
    # the NC pin is alone on its own net
    assert ("U1", "6") not in {x for m in got_named.values() for x in m}


def test_unknown_pin_rejected():
    with pytest.raises(ValueError):
        emitter.validate(Part("R9", "Device:R", "1k", {}, {"1": "A", "2": "B", "3": "C"}))
    with pytest.raises(ValueError):
        emitter.validate(Part("R9", "Device:R", "1k", {}, {"1": "A"}))   # undeclared pin


def test_passive_picker_basic_only():
    for (kind, value, size) in passives.TABLE:
        p = passives.pick(kind, value, size)
        assert p["lcsc"].startswith("C") and p["source"]
        assert p["basic"] or p["reason"], (kind, value, size)
    assert "2026-12-16" in passives.SRC
