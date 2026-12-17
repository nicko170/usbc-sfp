#!/usr/bin/env python3
"""Octilinear low-speed router (MIT).   octoroute.py PRE.kicad_pcb [OUT.json]

Routes every net the explicit stages left open (pcb/route_hs.py: high-speed pairs and supply strips,
pcb/fanout.py: BGA / connector / plane fan-out, pcb/cells.py: regulator cells) on a 0.1 mm raster:

  layers   F.Cu  (L1) short local connections, no tracks under the SFP cage
           In2.Cu (L3) horizontal preferred          B.Cu (L6) vertical preferred
           L2 / L5 are solid GND, L4 is the split power plane: never routed on
  shape    0 / 45 / 90 degree segments only; corners are single 45-degree mitres with a minimum leg
           (pcb/octoroute.c keeps heading and run length in the search state)
  rules    JLC clearances are built into the keep-away rasters: 0.1 mm copper-copper (0.2 mm to the
           high-speed classes), via hole to track 0.2 mm, hole to hole 0.25 mm, 0.4 mm to the board edge
  planes   a pad of a plane net (GND, the L4 rails: pcb/zones.L4_PLANES) that the fan-out could not reach is
           routed to the nearest legal via position over its plane
  order    shortest connections first, then by length; a connection that finds no path is probed through
           the other routed nets, the nets in its way are ripped up and re-queued; a final pass re-routes
           every net against the finished board to take out detours left by the ordering

Result: pcb/octorouted.json (tracks / vias + a signature of the board it was made for), applied by
pcb/lowspeed.py.
"""
import ctypes
import hashlib
import json
import os
import math
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb"), str(HW / "scripts")]
import route_hs  # noqa: E402
import zones  # noqa: E402
from pcbgeom import H, W, to_board  # noqa: E402

G = 0.1
NX, NY = int(round(W / G)) + 1, int(round(H / G)) + 1
RL = ["F.Cu", "In2.Cu", "B.Cu", "In3.Cu"]      # In3 (L4): between the plane polygons only
NL = len(RL)
LID = {n: getattr(pcbnew, n.replace(".", "_")) for n in ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]}
CLR, CLR_HS = 0.1, 0.2
L4_CLR = 0.2                       # rail strip to a plane polygon on L4
HOLE_TRK, PTH_TRK, HOLE_HOLE, EDGE = 0.2, 0.28, 0.25, 0.4
MARGIN = 0.02
VIA_D, VIA_DRILL = 0.3, 0.15
CLASSES = {"sig": 0.1, "pwr": 0.2, "bga": 0.09}
CAGE_FCU = (0.0, 0.0, 43.1, 17.15)             # chassis ground only on F.Cu under the SFP cage
BGA = (47.55, 5.75, 54.45, 12.65)              # ball field: only the fan-out's copper
VIA_COST, TURN_COST, SOFT = 22.0, 1.5, 40.0
TIGHT_CELLS = 4                    # ... and this many cells around any fixed copper
TIGHT_MARGIN = 1.5                 # mm around the DENSE parts where the corner rules are relaxed
HWEIGHT = 2.5                      # weighted A* while negotiating; the refinement pass searches exactly
PRES0, PRES_MUL, PRES_MAX, HIST_INC = 12.0, 2.0, 100.0, 4.0
MAX_ITER = int(os.environ.get("OCTO_ITER", 40))   # negotiated-congestion schedule
#        E     SE    S     SW    W     NW    N     NE
DCOST = [[1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5],       # F.Cu: short hops, no preferred direction
         [1.0, 2.0, 2.6, 2.0, 1.0, 2.0, 2.6, 2.0],       # In2.Cu: horizontal
         [2.6, 2.0, 1.0, 2.0, 2.6, 2.0, 1.0, 2.0],       # B.Cu: vertical
         [1.2, 1.2, 1.2, 1.2, 1.2, 1.2, 1.2, 1.2]]       # In3.Cu: any direction, outside the plane polygons
DENSE = ("U601", "U1")                              # fine-pitch parts whose nets are routed first
PWR_PAT = ("3V3", "1V8", "1V2", "0V9", "VBUS", "RP_1V1", "CLK25_VDD", "REFCLK", "GND", "VEFUSE")
OUT = HW / "pcb" / "octorouted.json"


def _lib():
    so = HW / "pcb" / "freerouting" / "octoroute.so"
    src = HW / "pcb" / "octoroute.c"
    so.parent.mkdir(exist_ok=True)
    if not so.exists() or so.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["gcc", "-O2", "-w", "-shared", "-fPIC", "-o", str(so), str(src), "-lm"], check=True)
    lib = ctypes.CDLL(str(so))
    lib.route.restype = ctypes.c_int
    lib.set_hweight.argtypes = [ctypes.c_float]
    return lib


LIB = None
P32 = ctypes.POINTER(ctypes.c_int32)
PU8 = ctypes.POINTER(ctypes.c_uint8)
PF = ctypes.POINTER(ctypes.c_float)


def ptr(a, t):
    return a.ctypes.data_as(t)


def cls_of(net):
    base = net.rsplit("/", 1)[-1]
    if base.startswith("REFCLK") and not base.endswith("_VDD"):
        return "sig"
    return "pwr" if base.startswith(PWR_PAT) else "sig"


def cell(x, y):
    return (min(NX - 1, max(0, int(round(x / G)))), min(NY - 1, max(0, int(round(y / G)))))


class Board:
    """keep-away rasters of the fixed copper, the nets' islands and their access cells"""

    def __init__(self, board):
        self.b = board
        self.ids = {}
        self.hs = {n for n in route_hs.hs_nets(board)}
        self.base = {k: np.zeros((NL, NY, NX), np.int32) for k in CLASSES}
        self.vbase = np.zeros((NY, NX), np.int32)
        self.vhole = np.zeros((NY, NX), np.uint8)
        self._build()

    def nid(self, name):
        if name not in self.ids:
            self.ids[name] = len(self.ids) + 1
        return self.ids[name]

    def _seg(self, arr, a, b, r, n):
        LIB.paint(NX, NY, ptr(arr, P32), ctypes.c_float(a[0] / G), ctypes.c_float(a[1] / G), ctypes.c_float(b[0] / G),
                  ctypes.c_float(b[1] / G), ctypes.c_float((r + MARGIN) / G), n)

    def _rect(self, arr, x0, y0, x1, y1, r, n):
        LIB.paint_rect(NX, NY, ptr(arr, P32), ctypes.c_float(x0 / G), ctypes.c_float(y0 / G), ctypes.c_float(x1 / G),
                       ctypes.c_float(y1 / G), ctypes.c_float((r + MARGIN) / G), n)

    def _clr(self, net):
        return CLR_HS if net in self.hs else CLR

    def _build(self):
        b = self.b
        hole = np.zeros((NY, NX), np.int32)
        for t in b.GetTracks():
            net = t.GetNetname()
            n, c = self.nid(net), self._clr(net)
            if t.GetClass() == "PCB_VIA":
                p = to_board(t.GetPosition())
                pr, hr = pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)) / 2, pcbnew.ToMM(t.GetDrillValue()) / 2
                for k, w in CLASSES.items():
                    # "bga" (0.09 mm escapes inside the ball field) keeps the same hole rule as everything else: JLC
                    # has no BGA exception for via hole to track (0.2 mm), only for track / space
                    r = max(pr + (0.09 if k == "bga" else c), hr + HOLE_TRK) + w / 2
                    for l in range(NL):
                        self._seg(self.base[k][l], p, p, r, n)
                self._seg(self.vbase, p, p, max(pr + c + VIA_D / 2, hr + HOLE_TRK + VIA_D / 2, pr + HOLE_TRK + VIA_DRILL / 2), n)
                self._seg(hole, p, p, hr + HOLE_HOLE + VIA_DRILL / 2, 1)
                self.vhole[cell(*p)[1], cell(*p)[0]] = 2
                continue
            a, e = to_board(t.GetStart()), to_board(t.GetEnd())
            hw = pcbnew.ToMM(t.GetWidth()) / 2
            ln = t.GetLayerName()
            if ln in RL:
                for k, w in CLASSES.items():
                    self._seg(self.base[k][RL.index(ln)], a, e, hw + (0.09 if k == "bga" else c) + w / 2, n)
            self._seg(self.vbase, a, e, hw + max(c + VIA_D / 2, HOLE_TRK + VIA_DRILL / 2), n)
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if not p.IsOnCopperLayer() and p.GetDrillSize().x == 0:
                    continue
                net = p.GetNetname()
                n = self.nid(net) if net else -1
                bb = p.GetBoundingBox()
                x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
                x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
                tht = p.GetDrillSize().x > 0
                layers = range(NL) if tht else [l for l in range(NL) if p.IsOnLayer(LID[RL[l]])]
                c = self._clr(net)
                for k, w in CLASSES.items():
                    for l in layers:
                        self._rect(self.base[k][l], x0, y0, x1, y1, (PTH_TRK if tht else c) + w / 2, n)
                if tht or p.IsOnLayer(pcbnew.F_Cu) or p.IsOnLayer(pcbnew.B_Cu):
                    self._rect(self.vbase, x0, y0, x1, y1, max((PTH_TRK if tht else c) + VIA_D / 2, HOLE_TRK + VIA_DRILL / 2), n)
                if tht:
                    q = to_board(p.GetPosition())
                    hr = max(pcbnew.ToMM(p.GetDrillSize().x), pcbnew.ToMM(p.GetDrillSize().y)) / 2
                    self._seg(hole, q, q, hr + HOLE_HOLE + VIA_DRILL / 2, 1)
                    if net:
                        self.vhole[cell(*q)[1], cell(*q)[0]] = 2
        # top-layer rail pours (pcb/zones.local_pours): obstacles for other nets
        import cells
        from matplotlib.path import Path as MPath
        from scipy import ndimage
        ys, xs = np.mgrid[0:NY, 0:NX]
        pts = np.column_stack([xs.ravel() * G, ys.ravel() * G])
        self.pours = []
        for z in b.Zones():
            if z.GetIsRuleArea() or not z.GetZoneName().startswith("POUR_"):
                continue
            ol = z.Outline().Outline(0)
            poly = [to_board(ol.CPoint(i)) for i in range(ol.PointCount())]
            inside = MPath(poly).contains_points(pts).reshape(NY, NX)
            n = self.nid(z.GetNetname())
            l = RL.index(z.GetLayerName())
            self.pours.append((z.GetNetname(), l, poly, inside))
            d = ndimage.distance_transform_edt(~inside) * G
            for k, w in CLASSES.items():
                m = d <= CLR + w / 2 + MARGIN
                a = self.base[k][l]
                a[m & (a != 0) & (a != n)] = -1
                a[m & (a == 0)] = n
            m = d <= CLR + VIA_D / 2 + MARGIN
            self.vbase[m & (self.vbase != 0) & (self.vbase != n)] = -1
            self.vbase[m & (self.vbase == 0)] = n
        # keep-out rule areas (USB-C body on F.Cu, Tag-Connect pad fields: no vias)
        ras = [z for z in b.Zones()] + [z for fp in b.GetFootprints() for z in fp.Zones()]
        for z in ras:
            if not z.GetIsRuleArea() or not (z.GetDoNotAllowTracks() or z.GetDoNotAllowVias()):
                continue
            ol = z.Outline().Outline(0)
            inside = MPath([to_board(ol.CPoint(i)) for i in range(ol.PointCount())]).contains_points(pts).reshape(NY, NX)
            inside = ndimage.binary_dilation(inside, iterations=3)
            if z.GetDoNotAllowVias():
                self.vbase[inside] = -1
            if z.GetDoNotAllowTracks():
                for l, ln in enumerate(RL):
                    if z.IsOnLayer(LID[ln]):
                        for k in CLASSES:
                            self.base[k][l][inside] = -1
        self.plane = {"GND": np.ones((NY, NX), np.uint8)}
        l4 = RL.index("In3.Cu")
        for name, poly, _ in zones.L4_PLANES:
            inside = MPath(poly).contains_points(pts).reshape(NY, NX)
            d = ndimage.distance_transform_edt(~inside) * G        # rail strips on L4 keep off the plane polygons
            n = self.nid(name)
            for k, w in CLASSES.items():
                m = d <= L4_CLR + w / 2 + MARGIN
                a = self.base[k][l4]
                a[m & (a != 0) & (a != n)] = -1
                a[m & (a == 0)] = n
            self.plane[name] = (ndimage.distance_transform_edt(inside) * G > 0.35).astype(np.uint8)
            self.plane_poly = getattr(self, "plane_poly", {})
            self.plane_poly[name] = MPath(poly)
        # keep-outs: board edge, F.Cu under the cage, the ball field
        e = int(math.ceil(EDGE / G)) + 1
        for a in list(self.base.values()) + [self.vbase[None]]:
            a[:, :e, :] = -1
            a[:, -e:, :] = -1
            a[:, :, :e] = -1
            a[:, :, -e:] = -1
        cx0, cy0, cx1, cy1 = [int(round(v / G)) for v in CAGE_FCU]
        bx0, by0, bx1, by1 = [int(round(v / G)) for v in BGA]
        for k in CLASSES:
            self.base[k][0, cy0:cy1 + 1, cx0:cx1 + 1] = -1
            if k != "bga":
                self.base[k][:, by0:by1 + 1, bx0:bx1 + 1] = -1
        self.vbase[by0 - 2:by1 + 3, bx0 - 2:bx1 + 3] = -1
        self.vhole[(hole > 0) & (self.vhole != 2)] = 1

    # --- connectivity ---------------------------------------------------------------------------------
    def islands(self):
        """net -> list of islands; an island = dict(items, cells[(l, x, y)], plane: bool)"""
        b = self.b
        per = {}
        for t in b.GetTracks():
            per.setdefault(t.GetNetname(), {"pads": [], "vias": [], "segs": []})
            d = per[t.GetNetname()]
            if t.GetClass() == "PCB_VIA":
                d["vias"].append((to_board(t.GetPosition()), pcbnew.ToMM(t.GetWidth(pcbnew.F_Cu)) / 2))
            else:
                d["segs"].append((t.GetLayerName(), to_board(t.GetStart()), to_board(t.GetEnd()), pcbnew.ToMM(t.GetWidth()) / 2,
                                  t.IsLocked()))
        for fp in b.GetFootprints():
            for p in fp.Pads():
                net = p.GetNetname()
                if not net or net.startswith("unconnected-") or (not p.IsOnCopperLayer() and p.GetDrillSize().x == 0):
                    continue
                bb = p.GetBoundingBox()
                x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
                x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
                tht = p.GetDrillSize().x > 0
                layers = set(LID) if tht else {n for n, i in LID.items() if p.IsOnLayer(i)}
                per.setdefault(net, {"pads": [], "vias": [], "segs": []})["pads"].append(
                    (f"{fp.GetReference()}.{p.GetNumber()}", to_board(p.GetPosition()), (x0, y0, x1, y1), layers, tht))
        out = {}
        for net, d in per.items():
            if not d["pads"]:
                continue
            items = [("pad", i) for i in range(len(d["pads"]))] + [("via", i) for i in range(len(d["vias"]))] + \
                    [("seg", i) for i in range(len(d["segs"]))] + [("plane", 0)] + \
                    [("pour", i) for i, pz in enumerate(self.pours) if pz[0] == net]
            idx = {it: i for i, it in enumerate(items)}
            par = list(range(len(items)))

            def find(i):
                while par[i] != i:
                    par[i] = par[par[i]]
                    i = par[i]
                return i

            def union(a, c):
                par[find(idx[a])] = find(idx[c])
            eps = 0.03

            def in_pad(q, pad, layer=None):
                x0, y0, x1, y1 = pad[2]
                return x0 - eps <= q[0] <= x1 + eps and y0 - eps <= q[1] <= y1 + eps and (layer is None or layer in pad[3])
            for vi, (q, r) in enumerate(d["vias"]):
                for pi, pad in enumerate(d["pads"]):
                    if in_pad(q, pad):
                        union(("via", vi), ("pad", pi))
                for vj in range(vi):
                    if math.hypot(q[0] - d["vias"][vj][0][0], q[1] - d["vias"][vj][0][1]) < r:
                        union(("via", vi), ("via", vj))
            for si, (ln, a, e, hw, _) in enumerate(d["segs"]):
                for q in (a, e):
                    for pi, pad in enumerate(d["pads"]):
                        if in_pad(q, pad, ln):
                            union(("seg", si), ("pad", pi))
                    for vi, (vq, r) in enumerate(d["vias"]):
                        if math.hypot(q[0] - vq[0], q[1] - vq[1]) <= r + eps:
                            union(("seg", si), ("via", vi))
                    for sj, (ln2, a2, e2, hw2, _) in enumerate(d["segs"]):
                        if sj != si and ln2 == ln and _pt_seg(q, a2, e2) <= hw2 + eps:
                            union(("seg", si), ("seg", sj))
            mp = self.plane_poly.get(net)
            for vi, (q, r) in enumerate(d["vias"]):
                if net == "GND" or (mp is not None and mp.contains_point(q)):
                    union(("via", vi), ("plane", 0))
            for pi, pad in enumerate(d["pads"]):
                if pad[4] and (net == "GND" or (mp is not None and mp.contains_point(pad[1]))):
                    union(("pad", pi), ("plane", 0))
            for i, pz in enumerate(self.pours):
                if pz[0] != net:
                    continue
                mpz = __import__("matplotlib.path", fromlist=["Path"]).Path(pz[2])
                for pi, pad in enumerate(d["pads"]):
                    x0, y0, x1, y1 = pad[2]
                    if RL[pz[1]] in pad[3] and mpz.contains_points([pad[1], (x0, y0), (x1, y0), (x0, y1), (x1, y1)]).any():
                        union(("pad", pi), ("pour", i))
                for vi, (q, r) in enumerate(d["vias"]):
                    if mpz.contains_point(q):
                        union(("via", vi), ("pour", i))
            groups = {}
            for it in items:
                groups.setdefault(find(idx[it]), []).append(it)
            isl = []
            hsnet = net in self.hs
            for g in groups.values():
                cells_, names = set(), []
                for kind, i in g:
                    if kind == "pad":
                        name, q, bb, layers, tht = d["pads"][i]
                        names.append(name)
                        cx, cy = cell(*q)
                        for l, ln in enumerate(RL):
                            if ln in layers:
                                cells_.add((l, cx, cy))
                    elif kind == "via":
                        cx, cy = cell(*d["vias"][i][0])
                        for l in range(NL):
                            cells_.add((l, cx, cy))
                    elif kind == "seg":
                        ln, a, e, hw, locked = d["segs"][i]
                        if ln in RL and not (hsnet and locked):
                            L = math.hypot(e[0] - a[0], e[1] - a[1])
                            for s in range(int(L / G) + 1):
                                f = s * G / L if L else 0
                                x, y = a[0] + (e[0] - a[0]) * f, a[1] + (e[1] - a[1]) * f
                                if abs(x / G - round(x / G)) < 0.02 and abs(y / G - round(y / G)) < 0.02:
                                    cells_.add((RL.index(ln), *cell(x, y)))
                isl.append({"cells": cells_, "names": names, "plane": ("plane", 0) in g,
                            "n": sum(1 for k, _ in g if k != "plane")})
            isl = [i for i in isl if i["cells"] or i["plane"]]
            out[net] = isl
        return out


def _pt_seg(p, a, b):
    dx, dy = b[0] - a[0], b[1] - a[1]
    L2 = dx * dx + dy * dy
    t = 0 if L2 == 0 else max(0, min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
    return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))


class Router:
    def __init__(self, board):
        global LIB
        LIB = LIB or _lib()
        self.B = Board(board)
        self.dyn = {k: np.zeros((NL, NY, NX), np.int32) for k in CLASSES}
        self.vdyn = np.zeros((NY, NX), np.int32)
        self.hdyn = np.zeros((NY, NX), np.uint8)
        self.own = np.zeros((NL, NY, NX), np.int32)        # net id of router centre lines (blocker lookup)
        self.hist = None                                   # negotiated routing: history cost per cell
        self.routes = {}                                   # net -> [ {cls, paths:[(l, [(x, y)..])], vias:[(x, y)]} ]
        self.dcost = np.array(DCOST, np.float32)
        self.buf = np.zeros(3 * 60000, np.int32)
        x0, y0, x1, y1 = [int(round(v / G)) for v in BGA]
        m = 9                                  # past the ring-0 dog-bone vias (0.5 mm out): normal rules from here
        # pockets between fan-out vias around the fine-pitch parts: corners may be square and follow directly
        self.tight = np.zeros((NY, NX), np.uint8)
        for ref in DENSE:
            bb = board.FindFootprintByReference(ref).GetBoundingBox(False, False)
            ax, ay = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
            ex, ey = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            self.tight[max(0, int((ay - TIGHT_MARGIN) / G)):int((ey + TIGHT_MARGIN) / G) + 1,
                       max(0, int((ax - TIGHT_MARGIN) / G)):int((ex + TIGHT_MARGIN) / G) + 1] = 1
        # ... and in the lanes between any fixed copper (decoupling via fields, connector pads): a lane two or
        # three cells wide cannot be entered with a minimum leg before every corner
        from scipy import ndimage
        near = ndimage.binary_dilation((self.B.base["sig"] != 0).any(axis=0), iterations=TIGHT_CELLS)
        self.tight[near] = 1
        LIB.set_tight(ptr(self.tight, PU8))
        self.bga_ring = {(1, x, y) for x in range(x0 - m, x1 + m + 1) for y in range(y0 - m, y1 + m + 1)
                         if x in (x0 - m, x1 + m) or y in (y0 - m, y1 + m)}

    # --- raster upkeep ---
    def _paint_route(self, net, r):
        n = self.B.nid(net)
        w = CLASSES[r["cls"]]
        for l, pts in r["paths"]:
            for a, e in zip(pts, pts[1:]):
                for k, wk in CLASSES.items():
                    self.B._seg(self.dyn[k][l], a, e, w / 2 + CLR + wk / 2 - MARGIN - 0.01, n)   # both on the raster
                self.B._seg(self.vdyn, a, e, w / 2 + max(CLR + VIA_D / 2, HOLE_TRK + VIA_DRILL / 2), n)
                self.B._seg(self.own[l], a, e, 0.01, n)
        for q in r["vias"]:
            for k, wk in CLASSES.items():
                for l in range(NL):
                    self.B._seg(self.dyn[k][l], q, q, max(VIA_D / 2 + CLR, VIA_DRILL / 2 + HOLE_TRK) + wk / 2, n)
            self.B._seg(self.vdyn, q, q, VIA_D / 2 + max(CLR + VIA_D / 2, HOLE_TRK + VIA_DRILL / 2), n)
            h32 = np.zeros((NY, NX), np.int32)
            self.B._seg(h32, q, q, VIA_DRILL + HOLE_HOLE, 1)
            self.hdyn[h32 > 0] = 1
            for l in range(NL):
                self.B._seg(self.own[l], q, q, 0.01, n)

    def rebuild(self, skip=None):
        for a in self.dyn.values():
            a[:] = 0
        self.vdyn[:] = 0
        self.hdyn[:] = 0
        self.own[:] = 0
        for net, rs in self.routes.items():
            if net == skip:
                continue
            for r in rs:
                self._paint_route(net, r)

    def conflicts(self, net):
        """cells [(l, x, y)] where the centre lines / vias of `net` lie in the keep-away of other router copper
        (call with the rasters rebuilt without `net`)"""
        n = self.B.nid(net)
        out = []
        for r in self.routes.get(net, []):
            d = self.dyn[r["cls"]]
            for l, x, y in r["cells"]:
                if d[l, y, x] not in (0, n):
                    out.append((l, x, y))
            for q in r["vias"]:
                x, y = cell(*q)
                if self.vdyn[y, x] not in (0, n) or (self.hdyn[y, x] and self.B.vhole[y, x] != 2):
                    out += [(l, x, y) for l in range(NL)]
        return out

    # --- one search ---
    def search(self, net, cls, src, dst, plane, soft=0.0, margin=6.0, layers=None):
        if layers is None:
            layers = (1, 1, 1, 1)
        n = self.B.nid(net)
        sm = np.zeros((NL, NY, NX), np.uint8)
        xs, ys = [], []
        for l, x, y in src:
            sm[l, y, x] = 1
            xs.append(x)
            ys.append(y)
        dm = None
        tx, ty = [], []
        if dst and plane is None and len(dst) < len(src):
            src, dst = dst, src                 # always search toward the smaller set (paths are symmetric)
            xs, ys = [], []
            sm[:] = 0
            for l, x, y in src:
                sm[l, y, x] = 1
                xs.append(x)
                ys.append(y)
            self.swapped = True
        else:
            self.swapped = False
        if dst:
            dm = np.zeros((NL, NY, NX), np.uint8)
            for l, x, y in dst:
                dm[l, y, x] = 1
                tx.append(x)
                ty.append(y)
        if plane is not None and not dst:
            m = int(8.0 / G)
            box = (max(0, min(xs) - m), max(0, min(ys) - m), min(NX - 1, max(xs) + m), min(NY - 1, max(ys) + m))
            tgt = plane > 0
        else:
            m = int(margin / G)
            box = (max(0, min(xs + tx) - m), max(0, min(ys + ty) - m), min(NX - 1, max(xs + tx) + m),
                   min(NY - 1, max(ys + ty) + m))
            tgt = dm.any(axis=0)
        from scipy import ndimage
        x0, y0, x1, y1 = box
        heur = np.zeros((NY, NX), np.float32)
        sub = tgt[y0:y1 + 1, x0:x1 + 1]
        if not sub.any():
            return None
        heur[y0:y1 + 1, x0:x1 + 1] = ndimage.distance_transform_edt(~sub)
        # a probe (soft > 0) may also pass the hole keep-away of router vias: their nets get ripped
        if soft > 0:                       # other nets' vias are negotiable (vdyn); the net's own holes are not
            own = np.zeros((NY, NX), np.int32)
            for r in self.routes.get(net, []):
                for q in r["vias"]:
                    self.B._seg(own, q, q, VIA_DRILL + HOLE_HOLE, 1)
            vh = np.where(self.B.vhole == 2, 2, np.maximum(self.B.vhole, own > 0)).astype(np.uint8)
        else:
            vh = np.where(self.B.vhole == 2, 2, np.maximum(self.B.vhole, self.hdyn)).astype(np.uint8)
        la = np.array(layers, np.uint8)
        k = LIB.route(NX, NY, NL, ptr(self.B.base[cls], P32), ptr(self.dyn[cls], P32), ptr(self.B.vbase, P32),
                      ptr(self.vdyn, P32), ptr(vh, PU8), n, ptr(sm, PU8), ptr(dm, PU8) if dm is not None else None,
                      ptr(plane, PU8) if plane is not None else None, ptr(self.dcost, PF), ptr(la, PU8),
                      ctypes.c_float(VIA_COST), ctypes.c_float(TURN_COST), ctypes.c_float(soft), *box, ptr(heur, PF),
                      ptr(self.hist, PF) if self.hist is not None else None,
                      ptr(self.buf, P32), len(self.buf))
        if k < 0:
            return None
        path = [(int(self.buf[3 * i]), int(self.buf[3 * i + 1]) % NX, int(self.buf[3 * i + 1]) // NX) for i in range(k)]
        return path[::-1] if self.swapped else path

    def geometry(self, net, cls, path):
        """node list -> {cls, paths, vias}; collinear nodes merged; layer changes become vias unless an
        existing via / plated hole of the net sits there"""
        paths, vias, cur = [], [], []
        for i, (l, x, y) in enumerate(path):
            if l == -1:
                if self.B.vhole[y, x] != 2:          # an existing via of the net already drops into the plane here
                    vias.append((x * G, y * G))
                break
            if cur and cur[0] != l:
                if len(cur[1]) > 1:
                    paths.append((cur[0], cur[1]))
                if self.B.vhole[y, x] != 2:
                    vias.append((x * G, y * G))
                cur = []
            if not cur:
                cur = [l, [(x, y)]]
            else:
                cur[1].append((x, y))
        if cur and len(cur[1]) > 1:
            paths.append((cur[0], cur[1]))
        out = []
        for l, pts in paths:
            s = [pts[0]]
            for a, b_ in zip(pts[1:], pts[2:] + [None]):
                if b_ is None or (a[0] - s[-1][0]) * (b_[1] - a[1]) != (a[1] - s[-1][1]) * (b_[0] - a[0]):
                    s.append(a)
            out.append((l, [(round(x * G, 4), round(y * G, 4)) for x, y in s]))
        return {"cls": cls, "paths": out, "vias": [(round(x, 4), round(y, 4)) for x, y in vias],
                "cells": [(l, x, y) for l, x, y in path if l >= 0]}

    def blockers(self, path):
        ids = set()
        R = 5
        for l, x, y in path:
            if l < 0:
                continue
            ids |= set(np.unique(self.own[:, max(0, y - R):y + R + 1, max(0, x - R):x + R + 1]).tolist())
        rev = {v: k for k, v in self.B.ids.items()}
        return {rev[i] for i in ids if i > 0}


def plan(R):
    """connections [(key, net, cls)] and the per-net island state"""
    isl = R.B.islands()
    state, conns = {}, []
    for net, il in isl.items():
        planes = net in R.B.plane
        if planes:
            open_ = [i for i in il if not i["plane"] and i["cells"]]
            if not open_:
                continue
            state[net] = {"islands": il, "plane": True}
            for i in open_:
                conns.append((net, id(i)))
        else:
            il = [i for i in il if i["cells"]]
            if len(il) < 2:
                continue
            state[net] = {"islands": il, "plane": False}
            for _ in range(len(il) - 1):
                conns.append((net, None))
    return state, conns


def dist_isl(a, b):
    pa = np.array([(x, y) for _, x, y in a["cells"]])
    pb = np.array([(x, y) for _, x, y in b["cells"]])
    if len(pa) > 400:
        pa = pa[:: len(pa) // 400]
    if len(pb) > 400:
        pb = pb[:: len(pb) // 400]
    d = np.abs(pa[:, None, :] - pb[None, :, :])
    return float(np.min(np.maximum(d[..., 0], d[..., 1]) + 0.41 * np.minimum(d[..., 0], d[..., 1]))) * G


def route_net(R, net, st, soft=0.0, log=None):
    """route one whole net (all its open islands); returns (ok, soft_paths) and fills R.routes[net]"""
    cls0 = cls_of(net)
    il = [dict(i, cells=set(i["cells"]), k=k) for k, i in enumerate(st["islands"])]
    R.routes[net] = []
    failed = []
    n = R.B.nid(net)
    for i in il:
        # an island whose copper ends inside the ball field (interior via of a dog-boned ball): 0.09 mm escape
        # on L3 between the via columns to the field's edge, normal width from there
        if i["cells"] and not i["plane"] and not any(R.B.base["sig"][l, y, x] in (0, n) for l, x, y in i["cells"]):
            LIB.set_minrun(1)                       # 0.25 mm lanes: corners may follow each other directly
            others = set().union(*[j["cells"] for j in il if j is not i]) if len(il) > 1 else set()
            inside = {c for c in others if BGA[0] < c[1] * G < BGA[2] and BGA[1] < c[2] * G < BGA[3] and c[0] == 1}
            path = (R.search(net, "bga", i["cells"], inside, None, soft, layers=(0, 1, 0, 0)) if inside else None) or \
                R.search(net, "bga", i["cells"], R.bga_ring, None, soft, layers=(0, 1, 0, 0))
            LIB.set_minrun(2)
            if path:
                g = R.geometry(net, "bga", path)
                R.routes[net].append(g)
                R._paint_route(net, g)
                i["cells"] = {path[-1]}
    if st["plane"]:
        root = [i for i in il if i["plane"]]
        tree = set().union(*[i["cells"] for i in root]) if root else set()
        todo = [i for i in il if not i["plane"]]
        todo.sort(key=lambda i: len(i["cells"]))
        for i in todo:
            path = None
            for cls in ([cls0, "sig"] if cls0 == "pwr" else [cls0]):
                path = R.search(net, cls, i["cells"], None, R.B.plane[net], soft)
                if not path and tree:              # far from its plane: join the net's copper instead
                    path = R.search(net, cls, i["cells"], tree, None, soft, margin=8.0)
                if path:
                    break
            if not path:
                failed.append(i)
                continue
            g = R.geometry(net, cls, path)
            R.routes[net].append(g)
            R._paint_route(net, g)
            tree |= i["cells"] | set(g["cells"])
        return failed
    # spanning tree: grow from the island with most copper, always attach the nearest remaining island
    il.sort(key=lambda i: -i["n"])
    tree = set(il[0]["cells"])
    rest = il[1:]
    treeisl = [il[0]]
    while rest:
        rest.sort(key=lambda i: min(dist_isl(i, t) for t in treeisl))
        i = rest.pop(0)
        path = None
        for cls in ([cls0, "sig"] if cls0 == "pwr" else [cls0]):
            path = R.search(net, cls, i["cells"], tree, None, soft)
            if path:
                break
        if not path:
            failed.append(i)
            continue
        g = R.geometry(net, cls, path)
        R.routes[net].append(g)
        R._paint_route(net, g)
        tree |= i["cells"] | set(g["cells"])
        treeisl.append({"cells": i["cells"] | set(g["cells"])})
    return failed


def run(board, log=print, seed=None):
    """negotiated congestion (PathFinder): every net is routed with a price on cells other nets keep away
    from (present price rising per round + a history price where conflicts keep coming back); the nets in
    conflict are re-routed until no two nets share a cell. Then a refinement pass re-routes every net hard
    against the finished board and keeps the shorter result."""
    R = Router(board)
    state, _ = plan(R)
    R.hist = np.zeros((NL, NY, NX), np.float32)

    def span(net):
        il = [i for i in state[net]["islands"] if i["cells"]]
        if state[net]["plane"]:
            return 0.0
        return max(dist_isl(il[0], j) for j in il[1:]) if len(il) > 1 else 0

    dense = {p.GetNetname() for ref in DENSE for p in board.FindFootprintByReference(ref).Pads()}
    order = sorted(state, key=lambda n: (cls_of(n) == "pwr", n not in dense, span(n), n))
    log(f"octoroute: {len(order)} nets to route")
    t0 = time.time()
    todo = list(order)
    failed_nets = {}
    pres = PRES0
    bad = {}
    if seed and Path(seed).exists():           # start from an earlier result: keep every route still legal here
        kept = load_seed(R, state, json.loads(Path(seed).read_text()))
        todo = [n for n in order if n not in kept]
        R.rebuild()
        pres = PRES0 * PRES_MUL ** 2
        log(f"octoroute: {len(kept)} nets kept from {seed}, {len(todo)} to route")
    LIB.set_hweight(HWEIGHT)
    for it in range(MAX_ITER):
        for net in todo:
            R.routes.pop(net, None)
            R.rebuild()
            t1 = time.time()
            f = route_net(R, net, state[net], soft=pres)
            if time.time() - t1 > 3:
                log(f"octoroute:   {net}: {time.time() - t1:.0f} s, {len(state[net]['islands'])} islands, failed {len(f)}")
            if f:
                failed_nets[net] = len(f)
            else:
                failed_nets.pop(net, None)
        # who is in conflict now
        bad = {}
        for net in list(R.routes):
            R.rebuild(skip=net)
            c = R.conflicts(net)
            if c:
                bad[net] = c
        R.rebuild()
        for net, cs in bad.items():
            for l, x, y in cs:
                R.hist[l, max(0, y - 1):y + 2, max(0, x - 1):x + 2] += HIST_INC
        if os.environ.get("OCTO_DEBUG"):
            rev = {v: k for k, v in R.B.ids.items()}
            for net, cs in bad.items():
                l, x, y = cs[len(cs) // 2]
                who = {rev.get(int(i)) for i in np.unique(R.own[:, max(0, y - 4):y + 5, max(0, x - 4):x + 5]) if i > 0} - {net}
                log(f"octoroute:   conflict {net}: {len(cs)} cells, e.g. {RL[l]} ({x * G:.1f}, {y * G:.1f}) with {sorted(who)}")
                if len(cs) <= 3:
                    log(f"      cells {cs}")
                    for r in R.routes[net]:
                        near = [c for c in r["cells"] if abs(c[1] - x) <= 6 and abs(c[2] - y) <= 6]
                        if near:
                            log(f"      own {r['cls']} {near} vias {r['vias']}")
                    for o in who:
                        for r in R.routes.get(o, []):
                            near = [c for c in r["cells"] if abs(c[1] - x) <= 6 and abs(c[2] - y) <= 6]
                            if near:
                                log(f"      {o} {r['cls']} {near} vias {[v for v in r['vias'] if abs(v[0] / G - x) <= 6 and abs(v[1] / G - y) <= 6]}")
        log(f"octoroute: round {it}: price {pres:.1f}, {len(bad)} nets in conflict, open {failed_nets} ({time.time() - t0:.0f} s)")
        ck = {"signature": signature(board), "open": dict(failed_nets, **{n: 0 for n in bad}), "nets": dump(R)}
        Path(str(OUT) + ".ckpt").write_text(json.dumps(ck))      # resume / inspect: OCTO_SEED=...ckpt
        if not bad or Path(str(OUT) + ".stop").exists():
            break
        todo = [n for n in order if n in bad or n in failed_nets]
        pres = min(PRES_MAX, pres * PRES_MUL)
    if bad:
        # still in conflict: the nets with the fewest pads lose their copper
        for net in sorted(bad, key=lambda n: len(R.routes[n])):
            R.rebuild(skip=net)
            if R.conflicts(net):
                del R.routes[net]
                failed_nets[net] = -1
        R.rebuild()
    R.hist = None
    LIB.set_hweight(1.0)

    def retry_open():
        for net in list(failed_nets):
            old = R.routes.pop(net, [])
            R.rebuild()
            f = route_net(R, net, state[net])
            if f and failed_nets[net] != -1 and len(f) >= failed_nets[net]:
                R.routes[net] = old
                R.rebuild()
            elif f:
                failed_nets[net] = len(f)
            else:
                del failed_nets[net]
    retry_open()
    log(f"octoroute: negotiated, open {failed_nets} ({time.time() - t0:.0f} s)")
    # refinement: every net again against the finished board (longest first), keep the shorter result
    for rnd in range(int(os.environ.get("OCTO_REFINE", 2))):
        improved = 0
        for net in sorted(R.routes, key=lambda n: -cost(R.routes[n])):
            if net in failed_nets:
                continue
            old = R.routes.pop(net)
            R.rebuild()
            f = route_net(R, net, state[net])
            if f or cost(R.routes[net]) >= cost(old) - 1e-6:
                R.routes[net] = old
                R.rebuild()
            else:
                improved += 1
        log(f"octoroute: refine {rnd}: {improved} nets shortened ({time.time() - t0:.0f} s)")
        retry_open()
        if not improved:
            break
    return R, failed_nets


def load_seed(R, state, data):
    """routes of an earlier run (pcb/octorouted.json) that are still legal on this board: every cell free in
    the keep-away rasters, every via legal, every open island of the net touched; returns the nets kept"""
    kept = set()
    for net, rs in data.get("nets", {}).items():
        if net not in state or net in data.get("open", {}):
            continue
        n = R.B.nid(net)
        routes, ok, allc = [], True, set()
        for r in rs:
            cls = min(CLASSES, key=lambda k: abs(CLASSES[k] - r["width"]))
            cells, paths = [], []
            for ln, pts in r["tracks"]:
                l = RL.index(ln)
                q = [(int(round(x / G)), int(round(y / G))) for x, y in pts]
                paths.append((l, [(round(x * G, 4), round(y * G, 4)) for x, y in q]))
                for (ax, ay), (bx, by) in zip(q, q[1:]):
                    k = max(abs(bx - ax), abs(by - ay))
                    cells += [(l, ax + (bx - ax) * i // k, ay + (by - ay) * i // k) for i in range(k + 1)] if k else []
            if any(R.B.base[cls][l, y, x] not in (0, n) for l, x, y in cells):
                ok = False
            for vx, vy in r["vias"]:
                cx, cy = cell(vx, vy)
                if R.B.vbase[cy, cx] not in (0, n) or R.B.vhole[cy, cx] == 1:
                    ok = False
                cells += [(l, cx, cy) for l in range(NL)]
            routes.append({"cls": cls, "paths": paths, "vias": [tuple(v) for v in r["vias"]], "cells": cells})
            allc |= set(cells)
        isl = [i for i in state[net]["islands"] if i["cells"] and not i["plane"]]
        if ok and routes and all(i["cells"] & allc for i in isl):
            R.routes[net] = routes
            kept.add(net)
    return kept


def cost(rs):
    c = 0.0
    for r in rs:
        for l, pts in r["paths"]:
            c += sum(math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(pts, pts[1:]))
        c += 2.0 * len(r["vias"])
    return c


def signature(board):
    items = []
    for fp in board.GetFootprints():
        p = fp.GetPosition()
        items.append(f"{fp.GetReference()} {p.x} {p.y} {fp.GetOrientationDegrees()} {fp.IsFlipped()}")
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            items.append(f"V {t.GetPosition().x} {t.GetPosition().y} {t.GetNetname()}")
        else:
            items.append(f"T {t.GetStart().x} {t.GetStart().y} {t.GetEnd().x} {t.GetEnd().y} {t.GetLayer()} {t.GetWidth()}")
    for z in board.Zones():
        ol = z.Outline()
        items.append(f"Z {z.GetZoneName()} {z.GetNetname()} " + " ".join(
            f"{ol.CVertex(i).x},{ol.CVertex(i).y}" for i in range(ol.TotalVertices())))
    return hashlib.sha256("\n".join(sorted(items)).encode()).hexdigest()[:16]


def dump(R):
    return {net: [{"width": CLASSES[r["cls"]], "tracks": [[RL[l], pts] for l, pts in r["paths"]], "vias": r["vias"]}
                  for r in rs] for net, rs in sorted(R.routes.items())}


def main(src, out=OUT, seed=None):
    board = pcbnew.LoadBoard(str(src))
    R, failed = run(board, lambda m: print(m, flush=True), seed or os.environ.get("OCTO_SEED"))
    data = {"signature": signature(board), "open": failed, "nets": dump(R)}
    Path(out).write_text(json.dumps(data, indent=0))
    print(f"octoroute: wrote {out}: {len(data['nets'])} nets, open {failed}")
    return failed


def apply(board, path=OUT):
    """add the routed tracks / vias to the board (pcb/lowspeed.py); refuses a result made for another board"""
    from pcbgeom import track, via
    data = json.loads(Path(path).read_text())
    if data["signature"] != signature(board):
        raise RuntimeError(f"{path} was routed for a different board: run `make route`")
    # the ball grid (and anything placed on it) sits 0.05 mm off the router's raster: a path that starts on a
    # fan-out via or escape end gets a link to its exact centre, so the join does not depend on the via staying
    anchors = {}
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            anchors.setdefault(t.GetNetname(), []).append((None, to_board(t.GetPosition())))
        elif t.IsLocked():
            anchors.setdefault(t.GetNetname(), []).extend([(t.GetLayerName(), to_board(t.GetStart())),
                                                           (t.GetLayerName(), to_board(t.GetEnd()))])
    n = 0
    for net, rs in data["nets"].items():
        # a path that ends on the middle of another segment of its net (T-junction): break that segment there,
        # so every junction is an end-to-end joint
        ends = {}
        for r in rs:
            for layer, pts in r["tracks"]:
                ends.setdefault(layer, set()).update({tuple(pts[0]), tuple(pts[-1])})
        for r in rs:
            for tr in r["tracks"]:
                layer, pts = tr[0], [tuple(p) for p in tr[1]]
                out = [pts[0]]
                for a, b_ in zip(pts, pts[1:]):
                    L = math.hypot(b_[0] - a[0], b_[1] - a[1])
                    mid = []
                    for q in ends.get(layer, ()):
                        t = ((q[0] - a[0]) * (b_[0] - a[0]) + (q[1] - a[1]) * (b_[1] - a[1])) / (L * L) if L else 0
                        if 1e-6 < t < 1 - 1e-6 and abs((q[0] - a[0]) * (b_[1] - a[1]) - (q[1] - a[1]) * (b_[0] - a[0])) < 1e-6 * max(L, 1):
                            mid.append((t, q))
                    out += [q for _, q in sorted(mid)] + [b_]
                tr[1] = out
        for r in rs:
            for layer, pts in r["tracks"]:
                pts = [tuple(p) for p in pts]
                for end in (0, -1):
                    q = pts[end]
                    near = [a for ly, a in anchors.get(net, ()) if ly in (None, layer) and 1e-3 < math.hypot(a[0] - q[0], a[1] - q[1]) < 0.08]
                    if near:
                        a = min(near, key=lambda a: math.hypot(a[0] - q[0], a[1] - q[1]))
                        pts = [a] + pts if end == 0 else pts + [a]
                track(board, net, layer, pts, r["width"])
                n += 1
            for q in r["vias"]:
                via(board, net, q[0], q[1], d=VIA_D, drill=VIA_DRILL)
    fix_acute(board)
    return n


_REMOVED = []


def fix_acute(board):
    """Two paths of a net that reach the same point 45 degrees apart (one straight, one diagonal: each was the
    shortest way there on its own) leave an acute corner between them. The diagonal's last piece is turned
    square onto the straight one instead, a T-junction inside the triangle the two already enclose (nothing
    else fits in there); the straight one is broken at the new joint. Router copper only; returns the count."""
    from pcbgeom import track
    fixed = 0
    for _ in range(4):
        ends = {}
        for t in board.GetTracks():
            if t.GetClass() != "PCB_TRACK":
                continue
            s, e = t.GetStart(), t.GetEnd()
            if math.hypot(e.x - s.x, e.y - s.y) < 100000:          # 0.1 mm: the links onto the ball grid are no corners
                continue
            ends.setdefault((t.GetNetCode(), t.GetLayer(), s.x, s.y), []).append((t, 0))
            ends.setdefault((t.GetNetCode(), t.GetLayer(), e.x, e.y), []).append((t, 1))
        todo = []
        at_j = {}                                                  # vias / pads / short links at a point: (x, y, layer) -> n
        for t in board.GetTracks():
            if t.GetClass() == "PCB_VIA":
                for l in (pcbnew.F_Cu, pcbnew.In2_Cu, pcbnew.In3_Cu, pcbnew.B_Cu):
                    at_j[(t.GetPosition().x, t.GetPosition().y, l)] = 1
            elif math.hypot(t.GetEnd().x - t.GetStart().x, t.GetEnd().y - t.GetStart().y) < 100000:
                for q in (t.GetStart(), t.GetEnd()):
                    at_j[(q.x, q.y, t.GetLayer())] = 1
        for fp in board.GetFootprints():
            for pd in fp.Pads():
                bb = pd.GetBoundingBox()
                for l in (pcbnew.F_Cu, pcbnew.B_Cu):
                    if pd.IsOnLayer(l):
                        at_j[("pad", l, len(at_j))] = (bb.GetLeft(), bb.GetTop(), bb.GetRight(), bb.GetBottom())
        pads = [(k[1], v) for k, v in at_j.items() if k[0] == "pad"]
        for (_, lay, x, y), ts in ends.items():
            if any(l == lay and b[0] <= x <= b[2] and b[1] <= y <= b[3] for l, b in pads):
                at_j[(x, y, lay)] = 1
        for (_, _, x, y), ts in ends.items():
            vs = [((t.GetEnd().x - x, t.GetEnd().y - y) if k == 0 else (t.GetStart().x - x, t.GetStart().y - y)) for t, k in ts]

            def cos(a, c):
                return (a[0] * c[0] + a[1] * c[1]) / (math.hypot(*a) * math.hypot(*c))
            if any(cos(vs[i], vs[j]) < -0.999 for i in range(len(vs)) for j in range(i)):
                continue
            for i in range(len(vs)):
                for j in range(i):
                    if 0.05 < cos(vs[i], vs[j]) < 0.999:
                        todo.append(((x, y), ts[i], vs[i], ts[j], vs[j], ts))
        done = set()
        for (x, y), a, va, c, vc, ts in todo:
            (d, kd, vd), (o, ko, vo) = ((a[0], a[1], va), (c[0], c[1], vc)) if va[0] and va[1] else ((c[0], c[1], vc), (a[0], a[1], va))
            if (vo[0] and vo[1]) or not (vd[0] and vd[1]) or d.IsLocked() or o.IsLocked() or id(d) in done or id(o) in done:
                continue
            lo, ld = math.hypot(*vo), math.hypot(*vd)
            tt = min(ld, lo * math.sqrt(2))                        # length of the diagonal's tail that is replaced
            px, py = x + vd[0] * tt / ld, y + vd[1] * tt / ld      # where the diagonal turns
            qx, qy = (px, y) if vo[1] == 0 else (x, py)            # its foot on the straight track
            P, Q = pcbnew.VECTOR2I(int(round(px)), int(round(py))), pcbnew.VECTOR2I(int(round(qx)), int(round(qy)))
            J = pcbnew.VECTOR2I(x, y)
            far_d = d.GetEnd() if kd == 0 else d.GetStart()
            far_o = o.GetEnd() if ko == 0 else o.GetStart()
            net, layer, wd, wo = d.GetNetname(), pcbnew.LayerName(d.GetLayer()), pcbnew.ToMM(d.GetWidth()), pcbnew.ToMM(o.GetWidth())
            board.Remove(d)
            _REMOVED.append(d)                                     # pcbnew: a removed item's wrapper must stay alive
            if tt < ld - 1:
                track(board, net, layer, [to_board(far_d), to_board(P)], wd)
            track(board, net, layer, [to_board(P), to_board(Q)], wd)
            if abs(Q.x - far_o.x) + abs(Q.y - far_o.y) > 1:        # break the straight track at the new joint
                board.Remove(o)
                _REMOVED.append(o)
                track(board, net, layer, [to_board(far_o), to_board(Q)], wo)
                if len(ts) > 2 or tt < ld - 1 or at_j.get((x, y, d.GetLayer()), 0) > 0:      # something else still ends at the old joint
                    track(board, net, layer, [to_board(Q), to_board(J)], wo)
            done |= {id(d), id(o)}
            fixed += 1
        if not done:
            break
    return fixed


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else OUT) else 0)
