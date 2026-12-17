"""Pre-order audit S1 (2026-12-17), made permanent: JLC's "Inner layer via hole to copper 0.2 mm" with no exception
inside the 0.5 mm-pitch ball field (https://jlcpcb.com/capabilities/pcb-capabilities, read 2026-12-17: "Via hole to
track 0.2mm", "Inner layer via hole to copper 0.2mm"; the only BGA allowances are "3 mil is acceptable in BGA
fan-outs" for track / space and "BGA pad to trace >= 0.1 mm (min. 0.09 mm for multilayer boards)").

The auditor's reproduction: add an independent 0.2 mm inner-layer hole rule to the project rules, refill every
zone, and look at the planes. On the audited board the L4 0V9_CORE plane fell from 2 islands into 8 and only 9 of
its 22 vias stayed on the main one. Here: every plane is one island, every plane-fed FPGA ball sits in it, the
refilled board is DRC-clean with nothing unconnected, and no rail lost plane vias."""
import json
import math
import re
import shutil

import pcbnew
import pytest

from conftest import HW, PCB, kicad_cli

pytestmark = pytest.mark.slow

AUDIT_RULE = '''
(rule "AUDIT JLC inner via hole to copper 0.2"
	(layer inner)
	(condition "A.Type == 'Via' || B.Type == 'Via'")
	(constraint hole_clearance (min 0.2mm)))
'''
# plane zone name -> net (pcb/zones.py). L4_GND is the fill between the rail polygons, not a plane.
PLANES = {"L2_GND": "GND", "L5_GND": "GND", "L4_0V9_CORE": "0V9_CORE", "L4_0V9_AQ": "0V9_AQ", "L4_3V3": "3V3",
          "L4_1V8": "1V8", "L4_3V3_AON": "3V3_AON", "L4_VBUS_C": "VBUS_C"}
# planes that reach under the FPGA: every ball of their nets must stand in the plane's copper (a ball of another
# plane net, e.g. the single 1V8 ball F12, is fed by a track: the DRC of the refilled board covers it), except
BALL_PLANES = ("L2_GND", "L5_GND", "L4_0V9_CORE", "L4_0V9_AQ")
LINKED = {"B2"}       # 0V9_CORE ball boxed in by the AQ strip, the 0V9_TQ escape and SerDes vias: L6 link to a plane via
# vias standing in each plane's copper on the board as ordered (regression floor; the audited board at 0.2 mm
# kept 9 of 22 on the core plane's main island)
MIN_PLANE_VIAS = {"L4_0V9_CORE": 22, "L4_0V9_AQ": 9}


def _xy(v):
    return (pcbnew.ToMM(v.x), pcbnew.ToMM(v.y))


@pytest.fixture(scope="module")
def refilled(tmp_path_factory):
    if not PCB.exists():
        pytest.skip("board not built")
    d = tmp_path_factory.mktemp("refill")
    out = d / PCB.name
    shutil.copy(PCB, out)
    shutil.copy(PCB.with_suffix(".kicad_pro"), out.with_suffix(".kicad_pro"))
    out.with_suffix(".kicad_dru").write_text(PCB.with_suffix(".kicad_dru").read_text() + AUDIT_RULE)
    board = pcbnew.LoadBoard(str(out))            # with its project: the filler takes the antipads from the rules
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(str(out), board)
    return out, board


def _inside(ps, i, p):
    q = pcbnew.VECTOR2I(pcbnew.FromMM(p[0]), pcbnew.FromMM(p[1]))
    if not ps.Outline(i).PointInside(q):
        return False
    return not any(ps.Hole(i, h).PointInside(q) for h in range(ps.HoleCount(i)))


def _main(ps):
    return max(range(ps.OutlineCount()), key=lambda i: ps.Outline(i).Area())


def _in_copper(ps, p):
    """the point and some copper 0.19 mm out (beyond a 0.25 mm via pad): the via stands in the plane's main
    island, it does not just touch it"""
    for i in [_main(ps)]:
        if _inside(ps, i, p):
            ring = [(p[0] + 0.19 * math.cos(math.radians(a)), p[1] + 0.19 * math.sin(math.radians(a))) for a in range(0, 360, 15)]
            return sum(_inside(ps, i, q) for q in ring) >= 3
    return False


def _fills(board):
    out = {}
    for z in board.Zones():
        if not z.GetIsRuleArea() and z.GetZoneName() in PLANES:
            assert z.GetNetname() == PLANES[z.GetZoneName()]
            out[z.GetZoneName()] = z.GetFilledPolysList(z.GetLayer())
    assert set(out) == set(PLANES)
    return out


def test_project_rules_have_no_inner_hole_exception():
    """the rule file itself: every via hole-clearance rule asks for >= 0.2 mm and none is tied to the BGA area"""
    text = "\n".join(l for l in PCB.with_suffix(".kicad_dru").read_text().splitlines() if not l.lstrip().startswith("#"))
    rules = re.findall(r'\(rule "([^"]+)"(.*?)(?=\n\(rule |\Z)', text, re.S)
    hole = [(n, b) for n, b in rules if "hole_clearance" in b]
    assert any("'Via'" in b and "isPlated" not in b for _, b in hole)
    for name, body in hole:
        assert "BGA_FANOUT" not in body and "intersectsArea" not in body, name
        assert float(re.search(r"hole_clearance \(min ([\d.]+)mm\)", body).group(1)) >= 0.2, name


def test_every_plane_is_one_island(refilled):
    _, board = refilled
    n = {name: ps.OutlineCount() for name, ps in _fills(board).items()}
    assert n == {name: 1 for name in PLANES}, n


def test_every_plane_ball_stands_in_its_plane(refilled):
    _, board = refilled
    fills = _fills(board)
    vias, segs = {}, {}
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            vias.setdefault(t.GetNetname(), []).append(_xy(t.GetPosition()))
        else:
            segs.setdefault(t.GetNetname(), []).append((_xy(t.GetStart()), _xy(t.GetEnd())))
    near = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1]) < 0.02  # noqa: E731
    bad, seen = [], {}
    for pad in board.FindFootprintByReference("U1").Pads():
        net = pad.GetNetname()
        planes = [name for name in BALL_PLANES if PLANES[name] == net]
        if not planes:
            continue
        seen[net] = seen.get(net, 0) + 1
        p = _xy(pad.GetPosition())
        # the ball's via: in the pad, or at the end of its dog-bone (a top-layer stub out of the pad)
        reach = {p} | {b if near(a, p) else a for a, b in segs.get(net, []) if near(a, p) or near(b, p)}
        own = [v for v in vias.get(net, []) if any(near(v, q) for q in reach)]
        if pad.GetNumber() in LINKED:                 # ... or the far end of its link, which must be a plane via
            ends = {b if near(a, own[0]) else a for a, b in segs[net] if near(a, own[0]) or near(b, own[0])}
            for _ in range(4):
                ends |= {b if any(near(a, e) for e in ends) else a for a, b in segs[net]
                         if any(near(a, e) or near(b, e) for e in ends)}
            own = [v for v in vias[net] if any(near(v, e) for e in ends) and not near(v, p)]
        for name in planes:
            if not any(_in_copper(fills[name], v) for v in own):
                bad.append((pad.GetNumber(), net, name))
    assert seen["0V9_CORE"] == 8 and seen["0V9_AQ"] == 4 and seen["GND"] >= 10, seen
    assert bad == []


def plane_vias(board, fills=None):
    """{plane: number of the net's vias standing in the copper of its (main) island}"""
    fills = fills or _fills(board)
    out = {}
    for name, ps in fills.items():
        out[name] = sum(1 for t in board.GetTracks() if t.GetClass() == "PCB_VIA" and t.GetNetname() == PLANES[name]
                        and _in_copper(ps, _xy(t.GetPosition())))
    return out


def test_plane_via_counts(refilled):
    _, board = refilled
    n = plane_vias(board)
    assert all(n[k] >= v for k, v in MIN_PLANE_VIAS.items()), n


def test_refilled_board_is_clean(refilled, tmp_path):
    """DRC of the refilled board with the audit rule in force: no violation, nothing unconnected (every rail ball
    still reaches its net: the planes did not fall apart, no inner track sits within 0.2 mm of a via hole)"""
    out, _ = refilled
    rpt = tmp_path / "drc.json"
    kicad_cli("pcb", "drc", "--severity-all", "--format", "json", "-o", rpt, out, check=False)
    d = json.loads(rpt.read_text())
    assert (len(d["violations"]), len(d["unconnected_items"])) == (0, 0), (d["violations"] + d["unconnected_items"])[:5]
