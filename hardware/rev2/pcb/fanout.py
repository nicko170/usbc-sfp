"""BGA and connector fan-out (Task 13, MIT).

GW5AT MBGA-132, 0.5 mm pitch, 0.25 mm NSMD pads, JLC 6-layer rules (ledger ruling, Task 1/13):
  * no track ever runs between two adjacent pads or vias: a via-in-pad grid leaves 0.5 mm between hole
    centres, and JLC's 0.2 mm via-hole-to-track rule needs >= 0.32 mm from a hole centre to a 0.09 mm
    track centreline. Escapes therefore follow the ball grid (orthogonal moves through via-free ball
    positions, or diagonal moves through the centre of a 2x2 ball square, 0.354 mm from its corners);
  * power / GND balls: via-in-pad (0.25/0.15 mm, JLC POFV, free on 6L) into the planes;
  * ring-0 signals: F.Cu stub straight out to the next grid position + via (dog-bone);
  * ring-1/2 signals and non-CORE power rails: via-in-pad, then a shortest escape on In2.Cu or B.Cu (never
    In3.Cu: the core plane's webs need its via-free sites) found on the ball grid against the real geometry
    already on the board (high-speed routes, dogbones, other escapes), ending in a via outside ring 0.
Balls owned by pcb/routes.yaml (high-speed pairs, dogbones) are skipped. Connector pads that cannot be
reached on F.Cu (USB-C B row, SFP+ pads under the cage) get via-in-pad. Everything is locked.
"""
import collections
import copy
import heapq
import math
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb"), str(HW / "scripts")]
import route_hs  # noqa: E402
from pcbgeom import H as BH, W as BW  # noqa: E402
from pcbgeom import LAYER, LNAME, VIA_D, VIA_DRILL, to_board, track, via  # noqa: E402

ROWS = "ABCDEFGHJKLMNP"
W = 0.09                    # escape track (JLC 3.5 mil, everywhere: no 3-mil exception needed)
HOLE_CLR = 0.2              # JLC via hole to track
CU_CLR = 0.09               # JLC track/space
HOLE_HOLE = 0.25            # plan 02 (JLC 0.2)
PLANE_NETS = {"GND", "0V9_CORE", "0V9_AQ"}   # reached through planes: L2/L5 GND, L4 CORE under the BGA,
                                             # L4 AQ strip under ball row A (pcb/zones.py)
# In3 (L4) belongs to the core plane inside the ball field: an escape there cuts the plane's webs to the VCC balls
# (at JLC's 0.2 mm inner-layer hole-to-copper the plane only passes via-free ball sites). L4 escapes are
# hand-made in pcb/routes.yaml where the plane does not need the sites.
SIGNAL_LAYERS = ["In2.Cu", "B.Cu"]
RAIL_LAYERS = ["In2.Cu", "B.Cu"]

# connector pads reached through via-in-pad (cannot be reached on F.Cu): USB-C B row (behind the A row),
# A9 VBUS (between the RX_B pair and A8); SFP+ host pads under the cage (F.Cu keep-out, ledger ruling)
CONNECTOR_VIP = {
    "J401": ["A9", "B4", "B5", "B6", "B7", "B9"],
    "J501": [str(i) for i in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 14, 15, 16, 17, 20)],
}


def is_nc(net):
    return not net or net.startswith("unconnected-")


class Obstacles:
    """Spatial hash of copper already on the board (other nets): via circles (all layers) and track
    segments per layer. Distances are centre-to-centre; the caller adds widths."""

    def __init__(self, board):
        self.cell = 1.0
        self.vias = collections.defaultdict(list)     # cell -> [(x, y, pad_r, hole_r, net)]
        self.segs = collections.defaultdict(list)     # (layer, cell) -> [(x0, y0, x1, y1, hw, net)]
        self.rects = collections.defaultdict(list)    # (layer, cell) -> [(x0, y0, x1, y1, net)]  SMD pads
        for t in board.GetTracks():
            if t.GetClass() == "PCB_VIA":
                x, y = to_board(t.GetPosition())
                self.add_via(x, y, pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)) / 2, pcbnew.ToMM(t.GetDrillValue()) / 2,
                             t.GetNetname())
            else:
                a, b = to_board(t.GetStart()), to_board(t.GetEnd())
                self.add_seg(LNAME.get(t.GetLayer()), a, b, pcbnew.ToMM(t.GetWidth()) / 2, t.GetNetname())
        for fp in board.GetFootprints():
            for p in fp.Pads():
                if not p.IsOnCopperLayer():          # paste-only apertures (QFN EP windows) are no copper
                    continue
                if p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
                    bb = p.GetBoundingBox()
                    x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
                    x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
                    L = "B.Cu" if p.IsOnLayer(pcbnew.B_Cu) else "F.Cu"
                    for c in self._cells(x0, y0, x1, y1):
                        self.rects[(L, c)].append((x0, y0, x1, y1, p.GetNetname()))
                    continue
                if p.GetDrillSize().x > 0:          # THT: treat as a big via on all layers
                    x, y = to_board(p.GetPosition())
                    r = max(pcbnew.ToMM(p.GetSize().x), pcbnew.ToMM(p.GetSize().y)) / 2
                    self.add_via(x, y, r, pcbnew.ToMM(p.GetDrillSize().x) / 2, p.GetNetname())

    def _cells(self, x0, y0, x1, y1):
        c = self.cell
        for i in range(math.floor(min(x0, x1) / c) - 1, math.floor(max(x0, x1) / c) + 2):
            for j in range(math.floor(min(y0, y1) / c) - 1, math.floor(max(y0, y1) / c) + 2):
                yield (i, j)

    def add_via(self, x, y, pr, hr, net):
        self.vias[(math.floor(x / self.cell), math.floor(y / self.cell))].append((x, y, pr, hr, net))

    def add_seg(self, layer, a, b, hw, net):
        for c in self._cells(a[0], a[1], b[0], b[1]):
            self.segs[(layer, c)].append((a[0], a[1], b[0], b[1], hw, net))

    def seg_ok(self, layer, a, b, hw, net):
        for c in self._cells(a[0], a[1], b[0], b[1]):
            for (x, y, pr, hr, n) in self.vias.get(c, ()):
                if n == net:
                    continue
                d = pt_seg(x, y, a, b)
                if d < hr + HOLE_CLR + hw - 1e-6 or d < pr + CU_CLR + hw - 1e-6:
                    return False
            for (x0, y0, x1, y1, w2, n) in self.segs.get((layer, c), ()):
                if n == net:
                    continue
                if seg_seg(a, b, (x0, y0), (x1, y1)) < hw + w2 + CU_CLR - 1e-6:
                    return False
        return True

    def via_ok(self, x, y, net, pr=VIA_D / 2, hr=VIA_DRILL / 2):
        for c in self._cells(x, y, x, y):
            for (vx, vy, vpr, vhr, n) in self.vias.get(c, ()):
                d = math.hypot(vx - x, vy - y)
                if d < hr + vhr + HOLE_HOLE - 1e-6:
                    return False
                if n != net and (d < pr + vpr + CU_CLR - 1e-6 or d < hr + vpr + HOLE_CLR - 1e-6):
                    return False
            for layer in LAYER:
                for (x0, y0, x1, y1, w2, n) in self.segs.get((layer, c), ()):
                    if n != net:
                        d = pt_seg(x, y, (x0, y0), (x1, y1))
                        if d < pr + w2 + CU_CLR - 1e-6 or d < hr + w2 + HOLE_CLR - 1e-6:
                            return False
                for (x0, y0, x1, y1, n) in self.rects.get((layer, c), ()):
                    if n != net:
                        d = math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1))
                        if d < pr + CU_CLR - 1e-6 or d < hr + HOLE_CLR - 1e-6:
                            return False
        return True

    def rect_ok(self, layer, a, b, hw, net):
        for c in self._cells(a[0], a[1], b[0], b[1]):
            for (x0, y0, x1, y1, n) in self.rects.get((layer, c), ()):
                if n == net:
                    continue
                # sample the segment against the rectangle
                for k in range(11):
                    x, y = a[0] + (b[0] - a[0]) * k / 10, a[1] + (b[1] - a[1]) * k / 10
                    if math.hypot(max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)) < hw + CU_CLR - 1e-6:
                        return False
        return True


def pt_seg(px, py, a, b):
    ax, ay = a
    bx, by = b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


def seg_seg(a, b, c, d):
    def ccw(p, q, r):
        return (r[1] - p[1]) * (q[0] - p[0]) - (q[1] - p[1]) * (r[0] - p[0])
    if (ccw(a, b, c) * ccw(a, b, d) < 0) and (ccw(c, d, a) * ccw(c, d, b) < 0):
        return 0.0
    return min(pt_seg(*c, a, b), pt_seg(*d, a, b), pt_seg(*a, c, d), pt_seg(*b, c, d))


class Grid:
    def __init__(self, u1):
        self.pads = {p.GetNumber(): p for p in u1.Pads()}
        a1 = to_board(self.pads["A1"].GetPosition())
        a2 = to_board(self.pads["A2"].GetPosition())
        b1 = to_board(self.pads["B1"].GetPosition())
        self.o = a1
        self.dc = (a2[0] - a1[0], a2[1] - a1[1])          # +1 column
        self.dr = (b1[0] - a1[0], b1[1] - a1[1])          # +1 row

    def xy(self, r, c):
        return (self.o[0] + (c - 1) * self.dc[0] + r * self.dr[0], self.o[1] + (c - 1) * self.dc[1] + r * self.dr[1])

    @staticmethod
    def rc(ball):
        return ROWS.index(ball[0]), int(ball[1:])

    @staticmethod
    def ring(r, c):
        return min(r, 13 - r, c - 1, 14 - c)

    @staticmethod
    def inside(r, c):
        return 0 <= r <= 13 and 1 <= c <= 14

    def outward(self, r, c):
        """unit grid step out of the ball field for a ring-0 ball (corner: row direction)"""
        if r == 0:
            return (-1, 0)
        if r == 13:
            return (1, 0)
        return (0, -1) if c == 1 else (0, 1)


def apply(board, fps):
    u1 = fps["U1"]
    g = Grid(u1)
    owned = route_hs.hs_balls()
    added = {"vip": 0, "stub": 0, "escape": 0, "conn_vip": 0}
    failures = []
    # 1. via-in-pad for every power/GND ball and every ring-1/2 signal ball (fixed obstacles first)
    escapes = []
    for ball, pad in sorted(g.pads.items()):
        net = pad.GetNetname()
        if ball in owned or is_nc(net):
            continue
        r, c = g.rc(ball)
        x, y = to_board(pad.GetPosition())
        ring = g.ring(r, c)
        rail = net.startswith(("0V9", "1V", "3V3", "VEFUSE"))
        if net == "GND" or rail or ring > 0:
            via(board, net, x, y, locked=True)
            added["vip"] += 1
            if net not in PLANE_NETS:
                escapes.append((ball, net, rail, ring))
        else:
            escapes.append((ball, net, rail, ring))
    base = Obstacles(board)
    # 2./3. plan every escape on a copy of the obstacle map; nets that fail move to the front and the plan
    # restarts from scratch (rip-up and retry), then the winning plan is written to the board
    order = [e for e in escapes if not (e[3] == 0 and not e[2])]
    order.sort(key=lambda e: (-e[3], e[2]))
    order += [e for e in escapes if e[3] == 0 and not e[2]]
    best = None
    for attempt in range(40):
        plan, failures = make_plan(g, copy.deepcopy(base), order)
        if best is None or len(failures) < len(best[1]):
            best = (plan, failures)
        if not failures:
            break
        order = [e for e in order if e[0] in failures] + [e for e in order if e[0] not in failures]
    plan, failures = best
    for kind, net, layer, pts in plan:
        if kind == "vip":
            via(board, net, *pts[0], locked=True)
            continue
        track(board, net, layer, pts, W, locked=True)
        via(board, net, *pts[-1], locked=True)
        added["stub" if kind == "stub" else "escape"] += 1
    # 4. connector via-in-pad
    for ref, pins in CONNECTOR_VIP.items():
        for p in fps[ref].Pads():
            if p.GetNumber() in pins and p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD:
                via(board, p.GetNetname(), *to_board(p.GetPosition()), locked=True)
                added["conn_vip"] += 1
    # 5. plane fan-out: every SMD pad on a plane net (GND, and CORE / AQ inside their L4 planes) gets a filled
    # via-in-pad (POFV), or a short stub + via where via-in-pad would clash; Specctra's batch router does not
    # fan out to planes, so this is done here, deterministically
    added["plane"], added["plane_failed"] = plane_fanout(board, fps)
    added["failed"] = failures
    if failures:
        print(f"fan-out: no escape for {failures}")
    return added


def _inside(poly, x, y):
    c = False
    for (x0, y0), (x1, y1) in zip(poly, poly[1:] + poly[:1]):
        if (y0 > y) != (y1 > y) and x < x0 + (y - y0) * (x1 - x0) / (y1 - y0):
            c = not c
    return c


def plane_fanout(board, fps):
    import zones
    planes = {"GND": None, **{name: poly for name, poly, _ in zones.L4_PLANES}}
    obs = Obstacles(board)
    have = [(*to_board(t.GetPosition()), t.GetNetname()) for t in board.GetTracks() if t.GetClass() == "PCB_VIA"]
    done, failed = 0, []
    for ref, fp in sorted(fps.items()):
        if ref == "U1" or (fp.IsFlipped() and not ref.startswith("TP")):
            continue
        for p in fp.Pads():
            net = p.GetNetname()
            if net not in planes or p.GetAttribute() != pcbnew.PAD_ATTRIB_SMD:
                continue
            cx, cy = to_board(p.GetPosition())
            poly = planes[net]
            if poly and not _inside(poly, cx, cy):
                continue
            if any(n == net and math.hypot(x - cx, y - cy) < 0.3 for x, y, n in have):
                continue                              # a via of the net is already in (or right at) this pad
            w, h = pcbnew.ToMM(p.GetBoundingBox().GetWidth()), pcbnew.ToMM(p.GetBoundingBox().GetHeight())
            d, dr = (0.45, 0.25) if min(w, h) >= 0.55 and net != "GND" else (VIA_D, VIA_DRILL)
            spots = [(cx, cy)]
            if min(w, h) > 1.6:                       # exposed / power pads: a small via array
                spots = [(cx + i * 0.8, cy + j * 0.8) for i in (-1, 0, 1) for j in (-1, 0, 1)
                         if abs(i * 0.8) < w / 2 - 0.3 and abs(j * 0.8) < h / 2 - 0.3]
            placed = 0
            for (x, y) in spots:
                if obs.via_ok(x, y, net, d / 2, dr / 2):
                    via(board, net, x, y, d=d, drill=dr, locked=True)
                    obs.add_via(x, y, d / 2, dr / 2, net)
                    have.append((x, y, net))
                    placed += 1
            if not placed:                            # stub out of the pad, 8 directions, 0.45..1.0 mm
                for r in (0.45, 0.6, 0.8, 1.0):
                    for k in range(8):
                        a = math.radians(45 * k)
                        x, y = cx + r * math.cos(a), cy + r * math.sin(a)
                        if not (0.6 <= x <= BW - 0.6 and 0.6 <= y <= BH - 0.6):     # copper-to-edge
                            continue
                        if obs.via_ok(x, y, net) and obs.seg_ok("F.Cu", (cx, cy), (x, y), 0.125, net) \
                                and obs.rect_ok("F.Cu", (cx, cy), (x, y), 0.125, net):
                            track(board, net, "F.Cu", [(cx, cy), (x, y)], 0.25, locked=True)
                            via(board, net, x, y, locked=True)
                            obs.add_seg("F.Cu", (cx, cy), (x, y), 0.125, net)
                            obs.add_via(x, y, VIA_D / 2, VIA_DRILL / 2, net)
                            placed = 1
                            break
                    if placed:
                        break
            if placed:
                done += 1
            else:
                failed.append(f"{ref}.{p.GetNumber()}")
    if failed:
        print(f"plane fan-out: no via for {failed}")
    return done, failed


def make_plan(g, obs, order):
    plan, failures = [], []
    for ball, net, rail, ring in order:
        r, c = g.rc(ball)
        x0, y0 = g.xy(r, c)
        if ring == 0 and not rail:              # ring-0 signal: F.Cu dog-bone stub out of the field
            dr, dc = g.outward(r, c)
            done = False
            for (rr, cc) in [(r + dr, c + dc), (r + 2 * dr, c + 2 * dc), (r + dr + dc, c + dc + dr),
                             (r + dr - dc, c + dc - dr)]:
                x1, y1 = g.xy(rr, cc)
                if obs.seg_ok("F.Cu", (x0, y0), (x1, y1), W / 2, net) and obs.via_ok(x1, y1, net):
                    plan.append(("stub", net, "F.Cu", [(x0, y0), (x1, y1)]))
                    obs.add_seg("F.Cu", (x0, y0), (x1, y1), W / 2, net)
                    obs.add_via(x1, y1, VIA_D / 2, VIA_DRILL / 2, net)
                    done = True
                    break
            if done:
                continue
            if not obs.via_ok(x0, y0, net):     # fall back to via-in-pad + inner escape
                failures.append(ball)
                continue
            plan.append(("vip", net, None, [(x0, y0)]))
            obs.add_via(x0, y0, VIA_D / 2, VIA_DRILL / 2, net)
        path = None
        for layer in (RAIL_LAYERS if rail else SIGNAL_LAYERS):
            path = search(g, obs, ball, net, layer)
            if path:
                break
        if not path:
            failures.append(ball)
            continue
        pts = [g.xy(*n) for n in path]
        plan.append(("escape", net, layer, pts))
        for a, b in zip(pts, pts[1:]):
            obs.add_seg(layer, a, b, W / 2, net)
        obs.add_via(*pts[-1], VIA_D / 2, VIA_DRILL / 2, net)
    return plan, failures


def search(g, obs, ball, net, layer, max_out=3):
    """Dijkstra on the extended ball grid; nodes inside the field must be free of other-net vias (the
    obstacle test does that), the goal is the first node outside ring 0 where a via fits."""
    start = g.rc(ball)
    dist = {start: 0.0}
    prev = {}
    pq = [(0.0, start)]
    moves = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
    while pq:
        d, (r, c) = heapq.heappop(pq)
        if d > dist.get((r, c), 1e9):
            continue
        if not g.inside(r, c) and (r, c) != start:
            x, y = g.xy(r, c)
            if obs.via_ok(x, y, net):
                path = [(r, c)]
                while path[-1] in prev:
                    path.append(prev[path[-1]])
                return path[::-1]
        for dr, dc in moves:
            nr, nc = r + dr, c + dc
            if not (-max_out <= nr <= 13 + max_out and 1 - max_out <= nc <= 14 + max_out):
                continue
            a, b = g.xy(r, c), g.xy(nr, nc)
            if not obs.seg_ok(layer, a, b, W / 2, net):
                continue
            nd = d + math.hypot(dr, dc) * (1.0 if g.inside(nr, nc) else 1.5)
            if nd < dist.get((nr, nc), 1e9):
                dist[(nr, nc)] = nd
                prev[(nr, nc)] = (r, c)
                heapq.heappush(pq, (nd, (nr, nc)))
    return None
