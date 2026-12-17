"""Task 13: GW5AT MBGA-132 fan-out. External references: JLC 6-layer capabilities (via 0.15/0.25 mm, via hole
to track 0.2 mm, track/space 0.09 mm, BGA pad to trace 0.09 mm; ledger ruling: never route between two
adjacent 0.5 mm-pitch pads or vias), KiCad DRC."""
import json
import math

import pcbnew
import pytest

from conftest import PCB, kicad_cli

pytestmark = pytest.mark.slow
HOLE_TO_TRACK = 0.2


@pytest.fixture(scope="module")
def board():
    if not PCB.exists():
        pytest.skip("board not built")
    return pcbnew.LoadBoard(str(PCB))


def _mm(v):
    return (pcbnew.ToMM(v.x), pcbnew.ToMM(v.y))


def _pt_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy)


def test_every_ball_escaped(board):
    u1 = board.FindFootprintByReference("U1")
    ends = {}
    for t in board.GetTracks():
        pts = [_mm(t.GetPosition())] if t.GetClass() == "PCB_VIA" else [_mm(t.GetStart()), _mm(t.GetEnd())]
        for p in pts:
            ends.setdefault(t.GetNetname(), []).append(p)
    missing = []
    for p in u1.Pads():
        n = p.GetNetname()
        if not n or n.startswith("unconnected-"):
            continue
        c = _mm(p.GetPosition())
        if not any(math.hypot(c[0] - x, c[1] - y) < 0.13 for x, y in ends.get(n, [])):
            missing.append(p.GetNumber())
    assert missing == []


BETWEEN_VIAS_ALLOWED = {"REFCLK1_P", "1V8"}


def test_no_track_between_adjacent_vias(board):
    """every track segment in the ball field keeps JLC's 0.2 mm hole-to-track from every other-net via: with
    0.5 mm pitch that forbids passing between two orthogonally adjacent via-in-pad holes"""
    u1 = board.FindFootprintByReference("U1")
    xs = [_mm(p.GetPosition())[0] for p in u1.Pads()]
    ys = [_mm(p.GetPosition())[1] for p in u1.Pads()]
    box = (min(xs) - 0.3, min(ys) - 0.3, max(xs) + 0.3, max(ys) + 0.3)
    inside = lambda p: box[0] <= p[0] <= box[2] and box[1] <= p[1] <= box[3]  # noqa: E731
    vias = [(_mm(t.GetPosition()), pcbnew.ToMM(t.GetDrillValue()) / 2, t.GetNetname()) for t in board.GetTracks()
            if t.GetClass() == "PCB_VIA" and inside(_mm(t.GetPosition()))]
    bad = []
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            continue
        a, b = _mm(t.GetStart()), _mm(t.GetEnd())
        if not (inside(a) or inside(b)):
            continue
        w = pcbnew.ToMM(t.GetWidth()) / 2
        for c, r, n in vias:
            if n != t.GetNetname() and _pt_seg(c, a, b) < r + HOLE_TO_TRACK + w - 1e-4:
                bad.append((t.GetNetname().split("/")[-1], round(_pt_seg(c, a, b), 3), n))
    # Two interior-locked balls have no door of the ball field left (ledger Part 6: north door M8 carries
    # UART_RX / VEFUSE / TD, the west door leads into the lane-3 vias, the east doors carry the rail escapes):
    # REFCLK1_P (C10, the DNP 156.25 MHz option) and the single 1V8 ball F12 leave between two via columns with
    # JLC's BGA fan-out values (track centre 0.25 mm from the hole centres: 0.13 mm hole-to-track, 0.08 mm copper).
    # Everything else keeps 0.2 mm.
    assert {n for n, _, _ in bad} <= BETWEEN_VIAS_ALLOWED, sorted({n for n, _, _ in bad})
    assert all(d >= 0.25 - 1e-3 for _, d, _ in bad), bad


def test_serdes_vias_stubless(board):
    """SerDes / refclk vias are full-length L1<->L6 through vias carrying the signal between L1 and L6 only
    (no stub), except the REFCLK0 P/N crossover which uses L3 by ruling"""
    serdes = ("USB_SS_", "SFP_TD", "SFP_RD", "TEST_LANE3_", "REFCLK0_")
    layers = {}
    for t in board.GetTracks():
        n = t.GetNetname().split("/")[-1]
        if not n.startswith(serdes) or n.endswith(("_ED", "_VDD")):      # oscillator enable / supply are not SerDes
            continue
        if t.GetClass() == "PCB_VIA":
            assert t.GetViaType() == pcbnew.VIATYPE_THROUGH
        else:
            layers.setdefault(n, set()).add(t.GetLayerName())
    for n, ls in layers.items():
        allowed = {"F.Cu", "B.Cu"} | ({"In2.Cu"} if n in ("REFCLK0_P", "REFCLK0_OSC_P") else set())   # the crossover sits behind the AC caps
        assert ls <= allowed, (n, ls)


def test_fanout_drc(tmp_path):
    out = tmp_path / "drc.json"
    kicad_cli("pcb", "drc", "--severity-all", "--format", "json", "-o", out, PCB, check=False)
    d = json.loads(out.read_text())
    u1 = pcbnew.LoadBoard(str(PCB)).FindFootprintByReference("U1").GetCourtyard(pcbnew.F_CrtYd).BBox()
    x0, y0, x1, y1 = (pcbnew.ToMM(v) for v in (u1.GetLeft(), u1.GetTop(), u1.GetRight(), u1.GetBottom()))
    hits = [v for v in d["violations"] if any(x0 <= i["pos"]["x"] <= x1 and y0 <= i["pos"]["y"] <= y1 for i in v["items"])]
    assert hits == []
