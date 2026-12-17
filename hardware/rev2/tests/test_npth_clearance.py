"""Re-audit N1 (2026-12-17): JLC "NPTH to Track 0.2mm" (https://jlcpcb.com/capabilities/pcb-capabilities). The
audited board had plane fill 0.1005 mm from the J501 pegs and the J601 / J602 Tag-Connect holes on all six layers.

Measured on the copper itself, independent of the .kicad_dru: every NPTH hole grown by 0.2 mm must not touch any
copper - track, arc, via, pad (also the hole's own footprint) or zone fill - on any copper layer. A second test keeps
the rule in the project file (the zone filler takes its knock-outs from it)."""
import re

import pytest

from conftest import PCB

pytestmark = pytest.mark.slow

NPTH_CLEARANCE = 0.2           # mm, JLC "NPTH to Track"
EPS = 0.002                    # mm: polygonisation error of the arcs (maxError below is 0.001 mm)
# the board's unplated holes (a footprint change must update this list on purpose)
EXPECTED = {"J501": 2, "J601": 3, "J602": 3}


@pytest.fixture(scope="module")
def board():
    pcbnew = pytest.importorskip("pcbnew")
    if not PCB.exists():
        pytest.skip("board not built")
    return pcbnew, pcbnew.LoadBoard(str(PCB))


def _npth(pcbnew, b):
    return [(fp.GetReference(), p) for fp in b.GetFootprints() for p in fp.Pads()
            if p.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH]


def test_npth_inventory(board):
    pcbnew, b = board
    got = {}
    for ref, _ in _npth(pcbnew, b):
        got[ref] = got.get(ref, 0) + 1
    assert got == EXPECTED


def test_no_copper_within_0p2_mm_of_an_npth(board):
    pcbnew, b = board
    err = pcbnew.FromMM(0.001)
    tracks = list(b.GetTracks())
    pads = [p for fp in b.GetFootprints() for p in fp.Pads()]
    zones = [z for z in b.Zones() if not z.GetIsRuleArea()]
    bad = []
    for ref, hole in _npth(pcbnew, b):
        keep = pcbnew.SHAPE_POLY_SET()
        hole.TransformHoleToPolygon(keep, pcbnew.FromMM(NPTH_CLEARANCE - EPS), err, pcbnew.ERROR_INSIDE)
        box = keep.BBox()
        for layer in b.GetEnabledLayers().CuStack():
            cu = pcbnew.SHAPE_POLY_SET()
            for t in tracks:
                if t.IsOnLayer(layer) and t.GetBoundingBox().Intersects(box):
                    t.TransformShapeToPolygon(cu, layer, 0, err, pcbnew.ERROR_INSIDE)
            for p in pads:
                if p.IsOnLayer(layer) and p.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH and p.GetBoundingBox().Intersects(box):
                    p.TransformShapeToPolygon(cu, layer, 0, err, pcbnew.ERROR_INSIDE)
            for z in zones:
                if z.IsOnLayer(layer) and z.HasFilledPolysForLayer(layer):
                    cu.Append(z.GetFilledPolysList(layer))
            if cu.OutlineCount() == 0:
                continue
            hit = pcbnew.SHAPE_POLY_SET(keep)
            hit.BooleanIntersection(cu)
            if hit.OutlineCount() and hit.Area() > 0:
                pos = hole.GetPosition()
                bad.append((ref, round(pcbnew.ToMM(pos.x), 3), round(pcbnew.ToMM(pos.y), 3), b.GetLayerName(layer),
                            round(hit.Area() / 1e12, 6)))
    assert bad == [], bad[:12]


def test_project_rules_keep_copper_off_npth():
    """the .kicad_dru holds an NPTH hole-clearance rule >= 0.2 mm for every layer (no layer clause), so DRC and the
    zone filler both apply it to tracks and zones"""
    text = "\n".join(l for l in PCB.with_suffix(".kicad_dru").read_text().splitlines() if not l.lstrip().startswith("#"))
    rules = re.findall(r'\(rule "([^"]+)"(.*?)(?=\n\(rule |\Z)', text, re.S)
    npth = [(n, b) for n, b in rules if "NPTH" in b and "hole_clearance" in b]
    assert npth, "no NPTH hole_clearance rule"
    for name, body in npth:
        assert "(layer" not in body, name
        assert "A.Pad_Type == 'NPTH, mechanical'" in body and "B.Pad_Type == 'NPTH, mechanical'" in body, name
        assert float(re.search(r"hole_clearance \(min ([\d.]+)mm\)", body).group(1)) >= NPTH_CLEARANCE, name
