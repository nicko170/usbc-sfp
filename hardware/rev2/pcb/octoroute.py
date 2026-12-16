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
from geom import H, W, to_board  # noqa: E402

G = 0.1
NX, NY = int(round(W / G)) + 1, int(round(H / G)) + 1
RL = ["F.Cu", "In2.Cu", "B.Cu"]
NL = len(RL)
LID = {n: getattr(pcbnew, n.replace(".", "_")) for n in ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]}
CLR, CLR_HS = 0.1, 0.2
HOLE_TRK, PTH_TRK, HOLE_HOLE, EDGE = 0.2, 0.28, 0.25, 0.4
MARGIN = 0.02
VIA_D, VIA_DRILL = 0.3, 0.15
CLASSES = {"sig": 0.1, "pwr": 0.2, "bga": 0.09}
CAGE_FCU = (0.0, 0.0, 43.1, 17.15)             # chassis ground only on F.Cu under the SFP cage
BGA = (47.55, 5.75, 54.45, 12.65)              # ball field: only the fan-out's copper
VIA_COST, TURN_COST, SOFT = 22.0, 1.5, 40.0
MAX_RIP = 8
#        E     SE    S     SW    W     NW    N     NE
DCOST = [[1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5, 1.5],       # F.Cu: short hops, no preferred direction
         [1.0, 2.0, 2.6, 2.0, 1.0, 2.0, 2.6, 2.0],       # In2.Cu: horizontal
         [2.6, 2.0, 1.0, 2.0, 2.6, 2.0, 1.0, 2.0]]       # B.Cu: vertical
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
                    r = max(pr + (0.075 if k == "bga" else c), hr + (0.1 if k == "bga" else HOLE_TRK)) + w / 2
                    if k == "bga":
                        r -= MARGIN + 0.005        # the lane between two 0.5 mm-pitch vias is exactly on the raster
                    for l in range(NL):
                        self._seg(self.base[k][l], p, p, r, n)
                self._seg(self.vbase, p, p, pr + c + VIA_D / 2, n)
                self._seg(hole, p, p, hr + HOLE_HOLE + VIA_DRILL / 2, 1)
                self.vhole[cell(*p)[1], cell(*p)[0]] = 2
                continue
            a, e = to_board(t.GetStart()), to_board(t.GetEnd())
            hw = pcbnew.ToMM(t.GetWidth()) / 2
            ln = t.GetLayerName()
            if ln in RL:
                for k, w in CLASSES.items():
                    self._seg(self.base[k][RL.index(ln)], a, e, hw + (0.075 if k == "bga" else c) + w / 2, n)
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
                    self._rect(self.vbase, x0, y0, x1, y1, (PTH_TRK if tht else c) + VIA_D / 2, n)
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
        self.plane = {"GND": np.ones((NY, NX), np.uint8)}
        for name, poly, _ in zones.L4_PLANES:
            inside = MPath(poly).contains_points(pts).reshape(NY, NX)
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
        self.routes = {}                                   # net -> [ {cls, paths:[(l, [(x, y)..])], vias:[(x, y)]} ]
        self.dcost = np.array(DCOST, np.float32)
        self.buf = np.zeros(3 * 60000, np.int32)
        x0, y0, x1, y1 = [int(round(v / G)) for v in BGA]
        m = 9                                  # past the ring-0 dog-bone vias (0.5 mm out): normal rules from here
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
            self.B._seg(self.vdyn, q, q, VIA_D + CLR, n)
            h32 = np.zeros((NY, NX), np.int32)
            self.B._seg(h32, q, q, VIA_DRILL + HOLE_HOLE, 1)
            self.hdyn[h32 > 0] = 1
            for l in range(NL):
                self.B._seg(self.own[l], q, q, 0.01, n)

    def rebuild(self):
        for a in self.dyn.values():
            a[:] = 0
        self.vdyn[:] = 0
        self.hdyn[:] = 0
        self.own[:] = 0
        for net, rs in self.routes.items():
            for r in rs:
                self._paint_route(net, r)

    # --- one search ---
    def search(self, net, cls, src, dst, plane, soft=0.0, margin=6.0, layers=(1, 1, 1)):
        n = self.B.nid(net)
        sm = np.zeros((NL, NY, NX), np.uint8)
        xs, ys = [], []
        for l, x, y in src:
            sm[l, y, x] = 1
            xs.append(x)
            ys.append(y)
        dm = None
        tx, ty = [], []
        if dst:
            dm = np.zeros((NL, NY, NX), np.uint8)
            for l, x, y in dst:
                dm[l, y, x] = 1
                tx.append(x)
                ty.append(y)
        if plane is not None and not dst:
            m = int(8.0 / G)
            box = (max(0, min(xs) - m), max(0, min(ys) - m), min(NX - 1, max(xs) + m), min(NY - 1, max(ys) + m))
            tb = (0, 0, 0, 0)
        elif plane is not None:
            box = (0, 0, NX - 1, NY - 1)
            tb = (0, 0, 0, 0)
        else:
            m = int(margin / G)
            box = (max(0, min(xs + tx) - m), max(0, min(ys + ty) - m), min(NX - 1, max(xs + tx) + m),
                   min(NY - 1, max(ys + ty) + m))
            tb = (min(tx), min(ty), max(tx), max(ty))
        # a probe (soft > 0) may also pass the hole keep-away of router vias: their nets get ripped
        vh = self.B.vhole if soft > 0 else np.where(self.B.vhole == 2, 2, np.maximum(self.B.vhole, self.hdyn)).astype(np.uint8)
        la = np.array(layers, np.uint8)
        k = LIB.route(NX, NY, NL, ptr(self.B.base[cls], P32), ptr(self.dyn[cls], P32), ptr(self.B.vbase, P32),
                      ptr(self.vdyn, P32), ptr(vh, PU8), n, ptr(sm, PU8), ptr(dm, PU8) if dm is not None else None,
                      ptr(plane, PU8) if plane is not None else None, ptr(self.dcost, PF), ptr(la, PU8),
                      ctypes.c_float(VIA_COST), ctypes.c_float(TURN_COST), ctypes.c_float(soft), *box, *tb, None,
                      ptr(self.buf, P32), len(self.buf))
        if k < 0:
            return None
        return [(int(self.buf[3 * i]), int(self.buf[3 * i + 1]) % NX, int(self.buf[3 * i + 1]) // NX) for i in range(k)]

    def geometry(self, net, cls, path):
        """node list -> {cls, paths, vias}; collinear nodes merged; layer changes become vias unless an
        existing via / plated hole of the net sits there"""
        paths, vias, cur = [], [], []
        for i, (l, x, y) in enumerate(path):
            if l == -1:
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
            path = (R.search(net, "bga", i["cells"], inside, None, soft, layers=(0, 1, 0)) if inside else None) or \
                R.search(net, "bga", i["cells"], R.bga_ring, None, soft, layers=(0, 1, 0))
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


def run(board, log=print):
    R = Router(board)
    state, _ = plan(R)

    def span(net):
        il = [i for i in state[net]["islands"] if i["cells"]]
        if state[net]["plane"]:
            return 0.0
        return max(dist_isl(il[0], j) for j in il[1:]) if len(il) > 1 else 0

    dense = {p.GetNetname() for ref in DENSE for p in board.FindFootprintByReference(ref).Pads()}
    # signals before rails (the filtered FPGA rails are routed around the signal escapes, not through them);
    # nets of the fine-pitch parts first, then shortest first
    order = sorted(state, key=lambda n: (cls_of(n) == "pwr", n not in dense, span(n), n))
    log(f"octoroute: {len(order)} nets to route")
    queue = list(order)
    rips = {}
    failed_nets = {}
    t0 = time.time()
    while queue:
        net = queue.pop(0)
        if net in R.routes:
            del R.routes[net]
            R.rebuild()
        failed = route_net(R, net, state[net])
        if not failed:
            failed_nets.pop(net, None)
            continue
        # probe through other nets' copper, rip what is in the way, retry
        del R.routes[net]
        R.rebuild()
        rips[net] = rips.get(net, 0) + 1
        if rips[net] > MAX_RIP:
            route_net(R, net, state[net])
            failed_nets[net] = len(failed)
            log(f"octoroute: {net}: {len(failed)} connection(s) open (gave up)")
            continue
        blk = set()
        for i in failed:
            tree = set().union(*[j["cells"] for k, j in enumerate(state[net]["islands"]) if k != i["k"] and j["cells"]]) if not state[net]["plane"] else None
            src = state[net]["islands"][i["k"]]["cells"]
            p = R.search(net, "sig", src, tree, R.B.plane[net] if state[net]["plane"] else None, soft=SOFT, margin=10.0)
            if p:
                blk |= R.blockers(p)
        blk.discard(net)
        blk = {b for b in blk if b in R.routes and rips.get(b, 0) <= MAX_RIP}
        if not blk:
            route_net(R, net, state[net])
            failed_nets[net] = len(failed)
            log(f"octoroute: {net}: {len(failed)} connection(s) open (no blockers found)")
            continue
        for b in blk:
            del R.routes[b]
            rips[b] = rips.get(b, 0) + 1
        R.rebuild()
        log(f"octoroute: {net} rips {sorted(blk)}")
        queue = [net] + sorted(blk, key=lambda n: (span(n), n)) + [q for q in queue if q not in blk]
    log(f"octoroute: first pass {time.time() - t0:.0f} s, open: {failed_nets}")

    def retry_open():
        for net in list(failed_nets):
            old = R.routes.pop(net, [])
            R.rebuild()
            f = route_net(R, net, state[net])
            if f and len(f) >= failed_nets[net]:
                R.routes[net] = old
                R.rebuild()
            elif f:
                failed_nets[net] = len(f)
            else:
                del failed_nets[net]
    retry_open()
    # refinement: every net again against the finished board (longest first), keep the shorter result
    for rnd in range(2):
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


def main(src, out=OUT):
    board = pcbnew.LoadBoard(str(src))
    R, failed = run(board)
    data = {"signature": signature(board), "open": failed, "nets": {}}
    for net, rs in sorted(R.routes.items()):
        data["nets"][net] = [{"width": CLASSES[r["cls"]], "tracks": [[RL[l], pts] for l, pts in r["paths"]], "vias": r["vias"]}
                             for r in rs]
    Path(out).write_text(json.dumps(data, indent=0))
    print(f"octoroute: wrote {out}: {len(data['nets'])} nets, open {failed}")
    return failed


def apply(board, path=OUT):
    """add the routed tracks / vias to the board (pcb/lowspeed.py); refuses a result made for another board"""
    from geom import track, via
    data = json.loads(Path(path).read_text())
    if data["signature"] != signature(board):
        raise RuntimeError(f"{path} was routed for a different board: run `make route`")
    n = 0
    for net, rs in data["nets"].items():
        for r in rs:
            for layer, pts in r["tracks"]:
                track(board, net, layer, [tuple(p) for p in pts], r["width"])
                n += 1
            for q in r["vias"]:
                via(board, net, q[0], q[1], d=VIA_D, drill=VIA_DRILL)
    return n


if __name__ == "__main__":
    sys.exit(1 if main(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else OUT) else 0)
