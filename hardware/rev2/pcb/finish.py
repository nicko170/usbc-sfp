"""Finishing pass on the routed, filled board (MIT):

  1. clean-up        unused fan-out vias / stubs (pcb/cleanup.py; high-speed copper is never touched)
  2. pour islands    a GND pour fragment below a minimum area is copper nobody needs (a sliver between two tracks
                     hanging on one via): the fill is repeated with a pour keep-out over each of them
                       signal layers  ISLAND_MIN[...] = 0.5 mm2  (cannot hold a stitching via with copper around it)
                       L4             3.0 mm2  (smaller than a decoupling capacitor's footprint: no use as a
                                      reference for the L3 tracks above it, the rail polygons around it are)
  3. GND stitching   through vias tying the L1 / L3 / L6 pours and the L4 GND areas to the L2 / L5 planes:
                     a ring along the board edge (2 mm pitch, 0.9 mm in) and a 2.5 mm grid, wherever a via
                     is legal (rasters of pcb/octoroute.py: clearances, hole-to-hole, keep-outs) and it does
                     not perforate an L4 rail polygon or sit in a pad. The high-speed layer changes have their
                     own return vias (pcb/routes.yaml `stitch:`).
  4. teardrops       on via and pad entries of the low-speed tracks (not on the impedance-controlled pairs, not
                     in the ball field), as KiCad teardrop areas; each is checked against the clearance rasters.

Called by pcb/build_pcb.py on the board loaded with its project (the zone filler needs the .kicad_dru).
"""
import math
import sys
from pathlib import Path

import numpy as np
import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb"), str(HW / "scripts")]
from pcbgeom import H, LAYER, W, mm, net, pt, to_board, via  # noqa: E402

ISLAND_MIN = {"F.Cu": 0.5, "In2.Cu": 0.5, "B.Cu": 0.5, "In3.Cu": 3.0}     # mm2, GND pours
EDGE_IN, EDGE_PITCH, GRID = 0.9, 2.0, 2.5
STITCH_D, STITCH_DRILL = 0.3, 0.15
TD_NAME = "$teardrop_padvia$"


def fill(board):
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())


def _keepout(board, layer_id, pts, name):
    z = pcbnew.ZONE(board)
    z.SetIsRuleArea(True)
    z.SetDoNotAllowCopperPour(True)
    for f in (z.SetDoNotAllowTracks, z.SetDoNotAllowVias, z.SetDoNotAllowPads, z.SetDoNotAllowFootprints):
        f(False)
    z.SetLayer(layer_id)
    z.SetZoneName(name)
    ol = z.Outline()
    ol.NewOutline()
    for p in pts:
        ol.Append(p)
    board.Add(z)


def trim_islands(board, rounds=8):
    """refill until no GND pour has an island below its layer's minimum; returns the number of keep-outs"""
    n = 0
    for _ in range(rounds):
        added = 0
        for z in list(board.Zones()):
            if z.GetIsRuleArea() or z.GetNetname() != "GND" or z.GetZoneName() == TD_NAME:
                continue
            lname = board.GetLayerName(z.GetLayer())
            lim = ISLAND_MIN.get(lname)
            if lim is None:
                continue
            ps = z.GetFilledPolysList(z.GetLayer())
            for i in range(ps.OutlineCount()):
                o = ps.Outline(i)
                if o.Area() / 1e12 >= lim:
                    continue
                one = pcbnew.SHAPE_POLY_SET()
                one.AddOutline(o)
                one.Inflate(mm(0.03), pcbnew.CORNER_STRATEGY_CHAMFER_ALL_CORNERS, mm(0.005))
                oo = one.Outline(0)
                _keepout(board, z.GetLayer(), [oo.CPoint(k) for k in range(oo.PointCount())], f"TRIM_{lname}_{n}")
                n += 1
                added += 1
        if not added:
            break
        fill(board)
    return n


def _raster(board):
    import octoroute
    octoroute.LIB = octoroute.LIB or octoroute._lib()
    return octoroute, octoroute.Board(board)


def stitch(board):
    """GND stitching vias (edge ring + grid); returns the count"""
    import zones
    from matplotlib.path import Path as MPath
    o, B = _raster(board)
    G = o.G
    gnd = B.nid("GND")
    rails = [MPath(poly) for name, poly, _ in zones.L4_PLANES]
    padmask = np.zeros((o.NY, o.NX), np.int32)
    for p in board.GetPads():
        bb = p.GetBoundingBox()
        x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
        x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
        B._rect(padmask, x0, y0, x1, y1, STITCH_D / 2 + 0.1, 1)
    cands = []
    nx, ny = int((W - 2 * EDGE_IN) / EDGE_PITCH), int((H - 2 * EDGE_IN) / EDGE_PITCH)
    for i in range(nx + 1):
        x = EDGE_IN + i * (W - 2 * EDGE_IN) / nx
        cands += [(x, EDGE_IN), (x, H - EDGE_IN)]
    for j in range(1, ny):
        y = EDGE_IN + j * (H - 2 * EDGE_IN) / ny
        cands += [(EDGE_IN, y), (W - EDGE_IN, y)]
    gx, gy = int((W - 4.0) / GRID), int((H - 4.0) / GRID)
    cands += [(2.0 + i * (W - 4.0) / gx, 2.0 + j * (H - 4.0) / gy) for j in range(gy + 1) for i in range(gx + 1)]
    hole = np.zeros((o.NY, o.NX), np.int32)
    n = 0

    def ok(x, y):
        cx, cy = o.cell(x, y)
        if B.vbase[cy, cx] not in (0, gnd) or B.vhole[cy, cx] or hole[cy, cx] or padmask[cy, cx]:
            return False
        return not any(r.contains_point((x, y), radius=0.4) or r.contains_point((x, y), radius=-0.4) for r in rails)
    for (x, y) in cands:
        for dx, dy in ((0, 0), (0.3, 0), (-0.3, 0), (0, 0.3), (0, -0.3), (0.5, 0.5), (-0.5, 0.5), (0.5, -0.5), (-0.5, -0.5)):
            qx, qy = round((x + dx) / G) * G, round((y + dy) / G) * G
            if ok(qx, qy):
                via(board, "GND", qx, qy, d=STITCH_D, drill=STITCH_DRILL)
                B._seg(hole, (qx, qy), (qx, qy), STITCH_DRILL + o.HOLE_HOLE + 0.6, 1)   # and 1 mm between stitches
                n += 1
                break
    return n


def _td_zone(board, netname, layer_id, pts):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer_id)
    z.SetNet(net(board, netname))
    ol = z.Outline()
    ol.NewOutline()
    for x, y in pts:
        ol.Append(pt(x, y))
    z.SetZoneName(TD_NAME)
    _td_zone.n = getattr(_td_zone, "n", 0) + 1
    z.SetAssignedPriority(100 + _td_zone.n)       # filled as an ordinary zone (keeps clearance to other nets);
    z.SetLocalClearance(mm(0.1))                  # patch_teardrops() marks it as a teardrop area in the file
    z.SetMinThickness(mm(0.0254))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_FULL)
    z.SetIslandRemovalMode(pcbnew.ISLAND_REMOVAL_MODE_NEVER)
    board.Add(z)
    return z


def teardrops(board, skip_nets=frozenset()):
    """teardrop areas where a track narrower than its via / pad leaves it; returns the count"""
    o, B = _raster(board)
    G = o.G
    bx0, by0, bx1, by1 = o.BGA
    vias, pads = {}, {}
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            x, y = to_board(t.GetPosition())
            vias.setdefault(t.GetNetname(), []).append((x, y, pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)) / 2))
    for p in board.GetPads():
        if p.GetNetname() and p.GetAttribute() == pcbnew.PAD_ATTRIB_SMD and p.GetShape(p.GetPrincipalLayer()) in (
                pcbnew.PAD_SHAPE_RECT, pcbnew.PAD_SHAPE_ROUNDRECT) and abs(p.GetOrientationDegrees() % 90) < 0.01:
            bb = p.GetBoundingBox()
            x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
            x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            pads.setdefault((p.GetNetname(), p.GetPrincipalLayer()), []).append((x0, y0, x1, y1))
    n = 0

    def clear(l, netname, pts):
        nid = B.nid(netname)
        a = B.base["sig"][l]
        for (ax, ay), (ex, ey) in zip(pts, pts[1:] + pts[:1]):
            L = math.hypot(ex - ax, ey - ay)
            for k in range(int(L / 0.05) + 1):
                f = k * 0.05 / L if L else 0
                cx, cy = o.cell(ax + (ex - ax) * f, ay + (ey - ay) * f)
                for dx, dy in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
                    if a[min(o.NY - 1, max(0, cy + dy)), min(o.NX - 1, max(0, cx + dx))] not in (0, nid):
                        return False
        return True
    for t in list(board.GetTracks()):
        if t.GetClass() != "PCB_TRACK" or t.GetNetname() in skip_nets or t.GetLayerName() not in o.RL:
            continue
        l = o.RL.index(t.GetLayerName())
        hw = pcbnew.ToMM(t.GetWidth()) / 2
        a, e = to_board(t.GetStart()), to_board(t.GetEnd())
        L = math.hypot(e[0] - a[0], e[1] - a[1])
        if L < 0.3:
            continue
        for (p, q) in ((a, e), (e, a)):                       # p = the end at the via / pad, q = the far end
            if bx0 - 0.8 < p[0] < bx1 + 0.8 and by0 - 0.8 < p[1] < by1 + 0.8:
                continue
            ux, uy = (q[0] - p[0]) / L, (q[1] - p[1]) / L
            nx_, ny_ = -uy, ux
            poly = None
            for (vx, vy, r) in vias.get(t.GetNetname(), ()):
                if math.hypot(vx - p[0], vy - p[1]) < 0.02 and r > hw * 1.6:
                    T = min(L * 0.9, r + 1.2 * r)             # tip of the drop, from the via centre
                    c, s = math.cos(math.radians(65)), math.sin(math.radians(65))
                    poly = [(vx + ux * T + nx_ * hw, vy + uy * T + ny_ * hw),
                            (vx + (ux * c + nx_ * s) * r * 0.98, vy + (uy * c + ny_ * s) * r * 0.98),
                            (vx, vy),
                            (vx + (ux * c - nx_ * s) * r * 0.98, vy + (uy * c - ny_ * s) * r * 0.98),
                            (vx + ux * T - nx_ * hw, vy + uy * T - ny_ * hw)]
                    break
            if poly is None and abs(ux * uy) < 1e-6:          # orthogonal entry into a rectangular pad
                for (x0, y0, x1, y1) in pads.get((t.GetNetname(), t.GetLayer()), ()):
                    if not (x0 - 1e-3 <= p[0] <= x1 + 1e-3 and y0 - 1e-3 <= p[1] <= y1 + 1e-3):
                        continue
                    if x0 <= q[0] <= x1 and y0 <= q[1] <= y1:
                        break                                  # the whole segment is inside the pad
                    if abs(ux) > 0.5:                          # leaves through a vertical edge
                        X = (x1 if ux > 0 else x0, p[1])
                        half = min(X[1] - y0, y1 - X[1], 3 * hw + 0.1) - 0.01
                    else:
                        X = (p[0], y1 if uy > 0 else y0)
                        half = min(X[0] - x0, x1 - X[0], 3 * hw + 0.1) - 0.01
                    room = L - math.hypot(X[0] - p[0], X[1] - p[1])
                    T = min(room * 0.9, 2.5 * half)
                    if half > hw * 1.5 and T > 0.15:
                        poly = [(X[0] + ux * T + nx_ * hw, X[1] + uy * T + ny_ * hw),
                                (X[0] + nx_ * half, X[1] + ny_ * half), (X[0] - ux * 0.05 + nx_ * half, X[1] - uy * 0.05 + ny_ * half),
                                (X[0] - ux * 0.05 - nx_ * half, X[1] - uy * 0.05 - ny_ * half),
                                (X[0] - nx_ * half, X[1] - ny_ * half), (X[0] + ux * T - nx_ * hw, X[1] + uy * T - ny_ * hw)]
                    break
            if poly and clear(l, t.GetNetname(), poly):
                _td_zone(board, t.GetNetname(), t.GetLayer(), poly)
                n += 1
    return n


def patch_teardrops(path):
    """mark the zones named TD_NAME as KiCad teardrop areas (the Python API cannot set the area type)"""
    import re
    txt = Path(path).read_text()
    pat = re.compile(r'(\(name "' + re.escape(TD_NAME) + r'"\)(?:(?!\(zone).)*?)(\(connect_pads)', re.S)
    txt, n = pat.subn(lambda m: m.group(1) + "(attr (teardrop (type padvia)))\n\t\t" + m.group(2)
                      if "(teardrop" not in m.group(1) else m.group(0), txt)
    Path(path).write_text(txt)
    return n


def apply(board):
    import cleanup
    import route_hs
    hs = route_hs.hs_nets(board)
    report = {"cleanup": cleanup.apply(board, protect=hs)}       # unused ends of the hand-made escapes are trimmed too
    fill(board)
    report["trimmed"] = trim_islands(board)
    report["stitch"] = stitch(board)
    report["teardrops"] = teardrops(board, skip_nets=hs)
    fill(board)
    report["trimmed"] += trim_islands(board)
    print(f"finish: {report}")
    return report
