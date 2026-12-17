#!/usr/bin/env python3
"""Independent high-speed checks (Task 14, MIT). Reads only the saved .kicad_pcb: copper geometry, vias
and zone fills. It does not use the router's waypoints; routes.yaml is read only for which nets form each
channel (FPGA ball -> series parts -> connector). External references: impedance geometry from the JLC
calculator (scripts/impedance.GEOMETRY), lengths/skews from the plan's limits (DS981 ">8 Gbps on-board").

  report() -> [PairResult]      python3 scripts/check_hs.py  (prints a table)
"""
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pcbnew
import yaml

HW = Path(__file__).resolve().parents[1]
PCB = HW / "opensfp_rev2.kicad_pcb"
sys.path[:0] = [str(HW / "scripts"), str(HW / "pcb")]
import impedance  # noqa: E402

REF = {"F.Cu": "In1.Cu", "B.Cu": "In4.Cu", "In2.Cu": "In1.Cu"}   # microstrip L1/L2, L6/L5; L3 crossover under L2
LID = {"F.Cu": pcbnew.F_Cu, "In1.Cu": pcbnew.In1_Cu, "In2.Cu": pcbnew.In2_Cu, "In3.Cu": pcbnew.In3_Cu,
       "In4.Cu": pcbnew.In4_Cu, "B.Cu": pcbnew.B_Cu}
LNAME = {v: k for k, v in LID.items()}

# channel = nets of one leg from the FPGA ball to the connector / loopback part, in order
CHANNELS = {
    "USB_TX_A": (["USB_SS_A_TX_P", "USB_SS_A_TXC_P"], ["USB_SS_A_TX_N", "USB_SS_A_TXC_N"], "USB_SS"),
    "USB_TX_B": (["USB_SS_B_TX_P", "USB_SS_B_TXC_P"], ["USB_SS_B_TX_N", "USB_SS_B_TXC_N"], "USB_SS"),
    "USB_RX_A": (["USB_SS_A_RX_P"], ["USB_SS_A_RX_N"], "USB_SS"),
    "USB_RX_B": (["USB_SS_B_RX_P"], ["USB_SS_B_RX_N"], "USB_SS"),
    "SFP_TD": (["SFP_TD_P", "SFP_TDC_P"], ["SFP_TD_N", "SFP_TDC_N"], "SFP_HS"),
    "SFP_RD": (["SFP_RD_P", "SFP_RDC_P"], ["SFP_RD_N", "SFP_RDC_N"], "SFP_HS"),
    "LANE3_TX": (["TEST_LANE3_TX_P"], ["TEST_LANE3_TX_N"], "SFP_HS"),      # ball -> AC caps
    "LANE3_RX": (["TEST_LANE3_RX_P"], ["TEST_LANE3_RX_N"], "SFP_HS"),
    "REFCLK0": (["REFCLK0_P", "REFCLK0_OSC_P"], ["REFCLK0_N", "REFCLK0_OSC_N"], "REFCLK"),
    "USB2": (["USB_C_DP", "USB_DP"], ["USB_C_DM", "USB_DM"], "USB2"),
}
ANTIPAD_CLR = 0.25       # pour clearance 0.2 (pcb/zones.py) + 0.05 tolerance for the fill's arc approximation
NECK_GAP = 0.15          # 100-ohm pairs between BGA via-in-pad holes (routes.yaml)


@dataclass
class PairResult:
    name: str
    net_p: str
    net_n: str
    length_mm: float
    length_n_mm: float
    skew_mm: float
    layers: set = field(default_factory=set)
    vias: tuple = (0, 0)
    min_gap_mm: float = 0.0
    gaps: list = field(default_factory=list)
    widths: set = field(default_factory=set)
    ref_plane_ok: bool = True
    ref_misses: list = field(default_factory=list)


def _mm(v):
    return pcbnew.ToMM(v)


def _xy(v):
    return (_mm(v.x), _mm(v.y))


def full_name(board, short):
    names = [str(n) for n in board.GetNetsByName().keys()]
    if short in names:
        return short
    hits = [n for n in names if n.split("/")[-1] == short]
    return hits[0] if len(hits) == 1 else None


class Board:
    def __init__(self, path=PCB):
        self.b = pcbnew.LoadBoard(str(path))
        self.tracks = {}
        self.vias = {}
        for t in self.b.GetTracks():
            if not t.IsLocked():     # the channel is the locked copper of route_hs/fanout; the low-speed router
                continue             # only adds unlocked stubs (lane-3 test pads, refclk-1 DNP) to HS nets
            d = self.vias if t.GetClass() == "PCB_VIA" else self.tracks
            d.setdefault(t.GetNetname(), []).append(t)
        self.fills = {}
        for z in self.b.Zones():
            if z.GetIsRuleArea() or z.GetNetname() != "GND":
                continue
            for L in ("In1.Cu", "In4.Cu", "In3.Cu"):
                if z.IsOnLayer(LID[L]):
                    self.fills.setdefault(L, []).append(z.GetFilledPolysList(LID[L]))
        u1 = self.b.FindFootprintByReference("U1")
        xs = [_mm(p.GetPosition().x) for p in u1.Pads()]
        ys = [_mm(p.GetPosition().y) for p in u1.Pads()]
        m = 0.6                       # ball field + one escape-via row (the fan-out vias outside ring 0)
        self.bga = (min(xs) - m, min(ys) - m, max(xs) + m, max(ys) + m)

    def segs(self, net):
        return [(_xy(t.GetStart()), _xy(t.GetEnd()), LNAME.get(t.GetLayer()), _mm(t.GetWidth()))
                for t in self.tracks.get(net, [])]

    def on_gnd(self, layer, x, y):
        p = pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))
        return any(f.Contains(p) for f in self.fills.get(layer, []))

    def antipads(self):
        """(x, y, r): round plane voids around every via and plated hole, r = copper radius + pour clearance"""
        if not hasattr(self, "_antipads"):
            # every via on the board (the low-speed router's are unlocked, so not in self.vias)
            ap = [(_mm(v.GetPosition().x), _mm(v.GetPosition().y), _mm(v.GetWidth(pcbnew.F_Cu)) / 2 + ANTIPAD_CLR)
                  for v in self.b.GetTracks() if v.GetClass() == "PCB_VIA"]
            ap += [(_mm(p.GetPosition().x), _mm(p.GetPosition().y),
                    max(_mm(p.GetSize().x), _mm(p.GetSize().y)) / 2 + ANTIPAD_CLR)
                   for p in self.b.GetPads() if p.GetDrillSize().x > 0]
            self._antipads = ap
        return self._antipads

    def in_antipad(self, x, y):
        return any(math.hypot(x - ax, y - ay) <= r for ax, ay, r in self.antipads())

    def in_bga(self, x, y):
        x0, y0, x1, y1 = self.bga
        return x0 <= x <= x1 and y0 <= y <= y1


def seg_len(s):
    (a, b, _, _) = s
    return math.hypot(b[0] - a[0], b[1] - a[1])


def _gap_samples(sp, sn):
    """parallel-run spacing (edge to edge) between P and N segments on the same layer"""
    out = []
    for (a, b, L, w) in sp:
        dx, dy = b[0] - a[0], b[1] - a[1]
        la = math.hypot(dx, dy)
        if la < 0.2:
            continue
        ux, uy = dx / la, dy / la
        best = None
        for (c, d, L2, w2) in sn:
            if L2 != L:
                continue
            ex, ey = d[0] - c[0], d[1] - c[1]
            lb = math.hypot(ex, ey)
            if lb < 0.2 or abs(ux * ey - uy * ex) / lb > 0.01:      # not parallel
                continue
            dist = abs((c[0] - a[0]) * uy - (c[1] - a[1]) * ux)      # perpendicular distance
            t0 = ((c[0] - a[0]) * ux + (c[1] - a[1]) * uy)
            t1 = ((d[0] - a[0]) * ux + (d[1] - a[1]) * uy)
            if min(max(t0, t1), la) - max(min(t0, t1), 0) < 0.2:   # overlap along the run
                continue
            if dist < 1.0 and (best is None or dist < best):
                best = dist - (w + w2) / 2
        if best is not None:
            out.append(round(best, 4))
    return out


def report(path=PCB):
    bd = Board(path)
    out = []
    for name, (pn, nn, cls) in CHANNELS.items():
        P = [full_name(bd.b, n) for n in pn]
        N = [full_name(bd.b, n) for n in nn]
        if None in P or None in N:
            continue
        sp = [s for n in P for s in bd.segs(n)]
        sn = [s for n in N for s in bd.segs(n)]
        lp = sum(map(seg_len, sp))
        ln = sum(map(seg_len, sn))
        vp = sum(len(bd.vias.get(n, [])) for n in P)
        vn = sum(len(bd.vias.get(n, [])) for n in N)
        gaps = _gap_samples(sp, sn)
        r = PairResult(name, P[0], N[0], round(lp, 3), round(ln, 3), round(abs(lp - ln), 3),
                       {s[2] for s in sp + sn}, (vp, vn), min(gaps) if gaps else 0.0, gaps,
                       {round(s[3], 4) for s in sp + sn})
        # reference plane: sample each segment every 0.1 mm at the centreline and +-3W, except (a) inside the
        # BGA ball field (via antipads unavoidable, DRC hole clearance covers it), (b) within 0.45 mm of the
        # pair's own layer-change vias or a GND stitch (the transition itself), (c) the deliberate L2 voids
        # under AC-cap pads (tests/test_hs.py::test_ac_cap_antipad). The +-3W edge samples may fall into the
        # round antipad of a neighbouring via / plated hole (a 0.65-1.5 mm hole in the plane next to the
        # trace, not a split); the centreline may not.
        own = [(_mm(v.GetPosition().x), _mm(v.GetPosition().y)) for n in P + N + ["GND"] for v in bd.vias.get(n, [])]
        # ... and the pair's own unlocked vias: the low-speed router's branch to a lane-3 test pad starts with one
        own += [(_mm(v.GetPosition().x), _mm(v.GetPosition().y)) for v in bd.b.GetTracks()
                if v.GetClass() == "PCB_VIA" and not v.IsLocked() and v.GetNetname() in P + N]
        voids = [(_mm(z.GetBoundingBox().GetLeft()), _mm(z.GetBoundingBox().GetTop()), _mm(z.GetBoundingBox().GetRight()),
                  _mm(z.GetBoundingBox().GetBottom())) for z in bd.b.Zones() if z.GetZoneName().startswith("ACVOID_")]
        for (a, b, L, w) in sp + sn:
            ref = REF.get(L)
            if not ref:
                continue
            n = max(2, int(seg_len((a, b, L, w)) / 0.1))
            dx, dy = b[0] - a[0], b[1] - a[1]
            la = math.hypot(dx, dy) or 1
            nx, ny = -dy / la, dx / la
            for i in range(n + 1):
                x, y = a[0] + dx * i / n, a[1] + dy * i / n
                if bd.in_bga(x, y) or any(math.hypot(x - vx, y - vy) < 0.45 for vx, vy in own):
                    continue
                if any(x0 - 0.3 <= x <= x1 + 0.3 and y0 - 0.3 <= y <= y1 + 0.3 for x0, y0, x1, y1 in voids):
                    continue
                for k in ((0, 3) if L != "In2.Cu" else (0,)):
                    for sgn in ((1, -1) if k else (1,)):
                        px, py = x + sgn * k * w * nx, y + sgn * k * w * ny
                        if not bd.on_gnd(ref, px, py) and not (k and bd.in_antipad(px, py)):
                            r.ref_plane_ok = False
                            r.ref_misses.append((L, round(px, 2), round(py, 2)))
        out.append(r)
    return out


if __name__ == "__main__":
    for r in report(sys.argv[1] if len(sys.argv) > 1 else PCB):
        print(f"{r.name:9} L={r.length_mm:7.3f}/{r.length_n_mm:7.3f} skew={r.skew_mm:5.3f} vias={r.vias} "
              f"gap_min={r.min_gap_mm:.3f} w={sorted(r.widths)} layers={sorted(r.layers)} "
              f"ref={'ok' if r.ref_plane_ok else 'MISS %d e.g. %s' % (len(r.ref_misses), r.ref_misses[:3])}")
