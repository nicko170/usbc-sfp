"""Schematic presentation rework: the drawing may change, the design may not."""
import json

import pytest

import netnorm
from conftest import HW


def test_netlist_unchanged_by_presentation():
    """kicad-cli netlist of the built schematic == the baseline captured before the rework
    (refdes, values, fields, footprints, symbol/sheet UUIDs, pins, nets); dates/paths/coordinates stripped."""
    import build_sch
    build_sch.main()
    base = json.loads(netnorm.BASELINE.read_text())
    got = netnorm.export()
    assert got == base, "\n".join(netnorm.diff(base, got))


SHEETS = ["opensfp_rev2", "power", "fpga_core", "fpga_serdes_clk", "usbc", "sfp", "mgmt", "bringup"]


@pytest.fixture(scope="module")
def built():
    import build_sch
    return build_sch.main()


def test_no_overlaps(built):
    """Every symbol, field, label, note and box inside the frame, off the title block, on the 50 mil grid;
    no overlapping text, no text on symbols, no wire through text or a symbol, no diagonal wires."""
    import sheetgeom
    bad = {s: sheetgeom.check(HW / f"{s}.kicad_sch") for s in SHEETS}
    assert not any(bad.values()), {s: v[:8] for s, v in bad.items() if v}


def test_title_blocks_and_paper(built):
    import sexp
    for s in SHEETS:
        tree = sexp.parse((HW / f"{s}.kicad_sch").read_text())[0]
        assert str(sexp.kid(tree, "paper")[1]) in ("A4", "A3", "A2"), s
        tb = sexp.kid(tree, "title_block")
        vals = {c[0]: [str(x) for x in c[1:]] for c in tb[1:]}
        assert vals["date"] == ["2026-12-16"] and vals["rev"] == ["A"], s
        assert vals["company"] == ["nicko170 / OpenSFP-USB"], s
        assert vals["title"][0].startswith("OpenSFP-USB rev2"), s
        comments = [str(c[2]) for c in sexp.kids(tb, "comment")]
        assert any("CERN-OHL-S-2.0" in c for c in comments), s


def test_every_sheet_is_drawn_by_hand(built):
    """Each sheet has its own drawing module (no automatic fallback layout) and uses real wires."""
    import sexp
    for s in SHEETS[1:]:
        assert (HW / "sch" / "drawings" / f"{s}.py").exists(), s
        tree = sexp.parse((HW / f"{s}.kicad_sch").read_text())[0]
        assert len(sexp.kids(tree, "wire")) > 20, s


def test_rails_are_power_symbols(built):
    """Power rails are drawn with power symbols, never with labels."""
    import emitter
    import sexp
    rails = {n for n in emitter.rails_of(built) if not n.startswith("SW_")}   # SW_* = switch nodes
    for s in SHEETS[1:]:
        tree = sexp.parse((HW / f"{s}.kicad_sch").read_text())[0]
        names = {str(l[1]) for k in ("label", "global_label") for l in sexp.kids(tree, k)}
        assert not (names & rails), (s, sorted(names & rails))
        assert any(str(sexp.kid(x, "lib_id")[1]).startswith("power:") for x in sexp.kids(tree, "symbol")), s
