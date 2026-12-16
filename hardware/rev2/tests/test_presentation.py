"""Schematic presentation rework: the drawing may change, the design may not."""
import json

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
