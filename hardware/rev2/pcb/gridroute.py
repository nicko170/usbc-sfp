#!/usr/bin/env python3
"""Grid maze router for the low-speed nets (Task 15, MIT).

Routes every connection still open on a board (after the Freerouting session, or instead of it) on a
0.05 mm raster over the three signal layers F.Cu / In2.Cu / B.Cu, with the JLC rules built into the
rasters (pcb/gridroute.c does the search):

  * a track centre may only sit where no other net's copper is within  max(clearance) + w/2  (netclass
    clearances from pcb/dsn_export.ROUTE_CLASSES; via / PTH holes add the JLC hole-to-track 0.2 / 0.28 mm)
  * a via (0.25/0.15, or 0.45/0.25 for the power classes) needs  max(clearance) + r  to copper on all six
    layers, hole-to-copper 0.2 mm and hole-to-hole 0.25 mm (DRU)
  * keep-outs as for Freerouting: no F.Cu track under the SFP cage, nothing new in the BGA ball field,
    0.3 mm to the board edge; high-current classes on the outer (1 oz) layers only
  * GND / 0V9_CORE / 0V9_AQ / VBUS islands are finished by a via into their plane (L2/L5, L4 polygons); for
    the small L4 polygons (MST_PLANE) the plane is one node of the net's spanning tree
  * pins of other nets cost extra within PROX (leave escape room); a connection that cannot be made rips up
    the router nets in its way (found by a probe search that may cross them) and re-queues them

Results go to pcb/gridrouted.json, which pcb/lowspeed.py adds to the board (reviewable data, like the SES).
  gridroute.py IN.kicad_pcb [OUT.json]
"""
import ctypes
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pcbnew
from matplotlib.path import Path as MplPath
from scipy import ndimage

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
import dsn_export  # noqa: E402
import zones  # noqa: E402
from pcbgeom import ORIGIN, H as BH, W as BW  # noqa: E402

G = 0.05                      # raster pitch, mm
MARGIN = 0.01                 # safety on every clearance (halo polygons are already circumscribed)
NX, NY = int(round(BW / G)) + 1, int(round(BH / G)) + 1
RL = ["F.Cu", "In2.Cu", "In3.Cu", "B.Cu"]      # In3 (L4) outside the CORE / AQ plane polygons
NL = len(RL)
ALL = ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]
LID = {n: getattr(pcbnew, n.replace(".", "_")) for n in ALL}
# cost knobs; GR_* environment overrides exist to run variants side by side (the best result is committed)
LCOST = [float(v) for v in os.environ.get("GR_LCOST", "1.25,1.0,1.6,1.0").split(",")]  # keep F.Cu for the GND
#                               pour, L4 for its GND fill, where possible
VIA_COST = float(os.environ.get("GR_VIA_COST", 24.0))   # cells (1.2 mm of track)
EDGE = 0.3
PROX, PROX_COST = 0.6, float(os.environ.get("GR_PROX_COST", 2.0))   # pin surroundings other nets pay extra for
REPAIR_ITERS, REPAIR_MAX_NETS = 80, 40
BLAME = 0.25                  # a connection blocks a lost one if its copper is this close to the ideal path
ESC_LEN = 1.0                 # reserved radial escape from each BGA fan-out via
SPOKE_ROOM = 0.6              # inner-layer free ring around GND THT pads (thermal spokes)
PLANE_ID = -2                 # prox marker: inside the L4 CORE plane (In3 tracks pay PROX_COST)
DEBUG = False
SOFT = 30.0                   # probe cost per cell of another router net (rip-up search)
MAX_RIP = 6                   # a net ripped this often is no longer ripped
HOLE_TRK, PTH_TRK, HOLE_HOLE = 0.2, 0.28, 0.25
BGA_CLR, BGA_HOLE = 0.075, 0.1   # DRU rules inside BGA_FANOUT (copper, via hole to copper)
CAGE_FCU = (0.0, 0.0, 43.1, 17.15)
MST_PLANE = {"VBUS"}          # plane nets whose islands may also join each other (pcb/zones.L4_PLANES)
BGA = (47.55, 5.75, 54.45, 12.65)
OUT = HW / "pcb" / "gridrouted.json"
BLOCK = -1
# KiCad netclass clearances (scripts/gen_project.py) where they differ from the DSN's uniform 0.15
KICAD_CLR = {"pwr": 0.1, "sig": 0.1}
SIGFIRST = {"pwr_l4": 0, "sig": 0, "hs": 0, "hs_usb": 0, "usb2": 0, "pwr": 0, "pwr_hi": 0, "pwr_core": 0}   # (signals-first tried: worse)
RANK = {"hs_usb": 3, "pwr_core": 0, "pwr_hi": 1, "pwr": 2, "usb2": 3, "hs": 3, "sig": 4}


def _mkclass(c):
    name, _, w, clr, via, layers = c
    vd, vh = (0.45, 0.25) if via == dsn_export.VIA_L else (0.25, 0.15)
    return dict(name=name, w=w, clr=KICAD_CLR.get(name, clr), vr=vd / 2, vh=vh / 2, vd=vd, drill=vh,
                allow=[1 if (layers is None or l in layers) else 0 for l in RL])


CLASSES = {c[0]: _mkclass(c) for c in dsn_export.ROUTE_CLASSES}
# fall-back for the high-current class where 0.35 mm does not fit (USB-C VBUS pads at 0.5 mm pitch): a 0.3 mm
# neck, still outer layers only
CLASSES["pwr_neck"] = dict(CLASSES["pwr_hi"], name="pwr_neck", w=0.3)
# BGA escape: 0.09 mm track, 0.075 mm clearance on L3 (DRU BGA_FANOUT rules), only from an island inside the
# ball field out to open space (1.2-2 mm outside the field); the normal class takes over from there
CLASSES["bga"] = dict(name="bga", w=0.09, clr=0.075, vr=0.125, vh=0.075, vd=0.25, drill=0.15, allow=[0, 1, 0, 0],
                      margin=0.0)     # 0.09 mm: also legal once outside the area; passes between 0.5 mm-pitch VIPs
CLASSES["hs_usb"] = dict(CLASSES["hs"], name="hs_usb", w=0.14, clr=0.15)
# last resort for the high-current classes: a 1.7 mm trace on L4 (0.5 oz; IPC-2221B 10 C: 1.06 A) outside the
# CORE / AQ polygons
CLASSES["pwr_l4"] = dict(CLASSES["pwr_hi"], name="pwr_l4", w=1.7, allow=[0, 0, 1, 0])
FALLBACK = {"pwr": ["sig"], "hs": ["sig"], "hs_usb": ["sig"], "usb2": ["sig"], "pwr_hi": ["pwr_neck", "pwr_l4"], "pwr_core": ["pwr_hi", "pwr_l4"]}


def in_bga(x, y):
    """inside the BGA_FANOUT rule area (pcb/zones.bga_area: ball field + 0.3 mm)"""
    x0, y0, x1, y1 = BGA
    return x0 - 0.05 <= x <= x1 + 0.05 and y0 - 0.05 <= y <= y1 + 0.05


def cls_of(net):
    if not net:
        return CLASSES["sig"]
    if net.rsplit("/", 1)[-1].startswith("USB_SS_"):      # KiCad USB_SS netclass clearance is 0.15 mm
        return CLASSES["hs_usb"]
    return CLASSES[dsn_export.route_class(net)[0]]


def mm(v):
    return pcbnew.ToMM(v)


def bxy(v):
    return mm(v.x) - ORIGIN[0], mm(v.y) - ORIGIN[1]


def _lib():
    src = HW / "pcb" / "gridroute.c"
    so = HW / "pcb" / "freerouting" / "gridroute.so"
    so.parent.mkdir(exist_ok=True)
    if not so.exists() or so.stat().st_mtime < src.stat().st_mtime:
        subprocess.run(["gcc", "-O2", "-shared", "-fPIC", "-o", str(so), str(src), "-lm"], check=True)
    lib = ctypes.CDLL(str(so))
    P, I, F = ctypes.c_void_p, ctypes.c_int, ctypes.c_float
    lib.route.argtypes = [I, I, I, P, P, P, P, P, P, P, I, P, P, P, P, P, F, F] + [I] * 8 + [P, F, P, I]
    lib.route.restype = I
    lib.los.argtypes = [I, I, P, P, P, I, F, F, F, F]
    lib.los.restype = I
    return lib


def _ptr(a):
    return a.ctypes.data_as(ctypes.c_void_p) if a is not None else None


# ---------------------------------------------------------------- rasterising
def poly_mask(pts):
    """board-mm polygon -> (x0, y0, bool mask) on the grid: exactly the cells whose centre is inside"""
    xy = np.asarray(pts, float) / G
    x0, y0 = max(0, int(math.floor(xy[:, 0].min()))), max(0, int(math.floor(xy[:, 1].min())))
    x1, y1 = min(NX - 1, int(math.ceil(xy[:, 0].max()))), min(NY - 1, int(math.ceil(xy[:, 1].max())))
    if x1 < x0 or y1 < y0:
        return None
    gy, gx = np.mgrid[y0:y1 + 1, x0:x1 + 1]
    inside = MplPath(xy).contains_points(np.column_stack([gx.ravel(), gy.ravel()]))
    return x0, y0, inside.reshape(gx.shape)


def circle_pts(cx, cy, r, n=24):
    r /= math.cos(math.pi / n)                    # circumscribed: never smaller than the circle
    return [(cx + r * math.cos(2 * math.pi * k / n), cy + r * math.sin(2 * math.pi * k / n)) for k in range(n)]


def capsule_pts(a, b, r, n=12):
    r /= math.cos(math.pi / (2 * n))
    ang = math.atan2(b[1] - a[1], b[0] - a[0])
    pts = []
    for (c, a0) in ((b, ang - math.pi / 2), (a, ang + math.pi / 2)):
        for k in range(n + 1):
            t = a0 + math.pi * k / n
            pts.append((c[0] + r * math.cos(t), c[1] + r * math.sin(t)))
    return pts


def sps_polys(sps):
    out = []
    for i in range(sps.OutlineCount()):
        o = sps.Outline(i)
        out.append([bxy(o.CPoint(k)) for k in range(o.PointCount())])
    return out


def mark(arr, m, net):
    if m is None:
        return
    x0, y0, mask = m
    win = arr[y0:y0 + mask.shape[0], x0:x0 + mask.shape[1]]
    mask = mask[:win.shape[0], :win.shape[1]]
    if net == BLOCK:
        win[mask] = BLOCK
        return
    cur = win[mask]
    win[mask] = np.where((cur == 0) | (cur == net), net, BLOCK)


def claim(arr, m, net):
    """reserve free cells for one net (cells already owned stay as they are)"""
    if m is not None:
        x0, y0, mask = m
        win = arr[y0:y0 + mask.shape[0], x0:x0 + mask.shape[1]]
        mask = mask[:win.shape[0], :win.shape[1]]
        win[mask & (win == 0)] = net


def paint_val(arr, m, v):
    if m is not None:
        x0, y0, mask = m
        arr[y0:y0 + mask.shape[0], x0:x0 + mask.shape[1]][mask] = v


def paint(arr, m):
    if m is not None:
        x0, y0, mask = m
        arr[y0:y0 + mask.shape[0], x0:x0 + mask.shape[1]] |= mask


# ---------------------------------------------------------------- the router
class Router:
    def __init__(self, board):
        self.b = board
        self.lib = _lib()
        self.netid, self.nets = {}, {}
        for name, ni in board.GetNetsByName().items():
            name = str(name)
            if name:
                self.netid[name] = ni.GetNetCode()
                self.nets[ni.GetNetCode()] = name
        self.fixed = {k: np.zeros((NL, NY, NX), np.int32) for k in CLASSES}
        self.vfixed = {k: np.zeros((NY, NX), np.int32) for k in CLASSES}
        self.rc = {k: np.zeros((NL, NY, NX), np.int16) for k in CLASSES}
        self.rx = {k: np.zeros((NL, NY, NX), np.int32) for k in CLASSES}
        self.vrc = {k: np.zeros((NY, NX), np.int16) for k in CLASSES}
        self.vrx = {k: np.zeros((NY, NX), np.int32) for k in CLASSES}
        self.hrc = {k: np.zeros((NY, NX), np.int16) for k in CLASSES}
        self.prox = np.zeros((NL, NY, NX), np.int32)
        self.routes = {}             # net -> {"segs": [(L, a, b)], "vias": [(x, y)], "idx": {...}}
        self.rips = {}
        self.fails = []
        self._nonet = 10_000_000
        t = time.time()
        self._build()
        print(f"gridroute: rasters built in {time.time() - t:.0f} s", flush=True)

    def _item_id(self, netcode):
        if netcode > 0:
            return netcode
        self._nonet += 1
        return self._nonet

    def _grow(self, item, layer, g):
        sps = pcbnew.SHAPE_POLY_SET()
        item.TransformShapeToPolygon(sps, LID[layer], pcbnew.FromMM(g), pcbnew.FromMM(0.002), pcbnew.ERROR_OUTSIDE)
        return sps_polys(sps)

    def _add_copper(self, item, nid, clr_item, layers, polys_at=None, bga=False):
        """pre-existing copper of one item (on `layers`) into every class raster; inside the BGA_FANOUT area
        the DRU's 0.075 mm copper / 0.1 mm hole clearances replace the netclass ones"""
        for kname, k in CLASSES.items():
            c = BGA_CLR if bga else max(clr_item, k["clr"])
            gt = c + k["w"] / 2 + (k.get("margin", MARGIN) if bga else MARGIN)
            gv = max(c + k["vr"], k["vh"] + (BGA_HOLE if bga else HOLE_TRK)) + (k.get("margin", MARGIN) if bga else MARGIN)
            for L in layers:
                if L in RL:
                    for poly in (polys_at(L, gt) if polys_at else self._grow(item, L, gt)):
                        mark(self.fixed[kname][RL.index(L)], poly_mask(poly), nid)
                for poly in (polys_at(L, gv) if polys_at else self._grow(item, L, gv)):
                    mark(self.vfixed[kname], poly_mask(poly), nid)
                if polys_at:                          # vias: same shape on every layer
                    for L2 in layers[1:]:
                        if L2 in RL:
                            for poly in polys_at(L2, gt):
                                mark(self.fixed[kname][RL.index(L2)], poly_mask(poly), nid)
                    break

    def _add_hole(self, x, y, hr, nid, plated, bga=False):
        for kname, k in CLASSES.items():
            rt = hr + (BGA_HOLE if bga else (PTH_TRK if plated else HOLE_TRK)) + k["w"] / 2 + (k.get("margin", MARGIN) if bga else MARGIN)
            for li in range(NL):
                mark(self.fixed[kname][li], poly_mask(circle_pts(x, y, rt)), nid)
            mark(self.vfixed[kname], poly_mask(circle_pts(x, y, hr + k["vh"] + HOLE_HOLE + (k.get("margin", MARGIN) if bga else MARGIN))), BLOCK)
            mark(self.vfixed[kname], poly_mask(circle_pts(x, y, hr + k["vr"] + HOLE_TRK + (k.get("margin", MARGIN) if bga else MARGIN))), nid)

    def _build(self):
        b = self.b
        for fp in b.GetFootprints():
            for p in fp.Pads():
                if not p.IsOnCopperLayer():
                    if p.GetDrillSize().x > 0:
                        x, y = bxy(p.GetPosition())
                        self._add_hole(x, y, mm(p.GetDrillSize().x) / 2, BLOCK, False)
                    continue
                nid = self._item_id(p.GetNetCode())
                layers = [L for L in ALL if p.IsOnLayer(LID[L]) and p.FlashLayer(LID[L])]
                self._add_copper(p, nid, cls_of(p.GetNetname())["clr"], layers, bga=in_bga(*bxy(p.GetPosition())))
                for L in layers:
                    if L in RL:
                        for poly in self._grow(p, L, PROX):
                            mark(self.prox[RL.index(L)], poly_mask(poly), nid)
                if p.GetDrillSize().x > 0:
                    x, y = bxy(p.GetPosition())
                    self._add_hole(x, y, mm(max(p.GetDrillSize().x, p.GetDrillSize().y)) / 2, nid,
                                   p.GetAttribute() == pcbnew.PAD_ATTRIB_PTH)
                    if p.GetNetname() == "GND":     # room for the inner pours' thermal spokes
                        r = max(mm(p.GetSize().x), mm(p.GetSize().y)) / 2 + SPOKE_ROOM
                        for kname, k in CLASSES.items():
                            for L in ("In2.Cu", "In3.Cu", "B.Cu"):
                                mark(self.fixed[kname][RL.index(L)], poly_mask(circle_pts(x, y, r + k["w"] / 2)), nid)
        for t in b.GetTracks():
            nid = self._item_id(t.GetNetCode())
            clr = cls_of(t.GetNetname())["clr"]
            if t.GetClass() == "PCB_VIA":
                x, y = bxy(t.GetPosition())
                r = mm(t.GetWidth(pcbnew.F_Cu)) / 2
                self._add_copper(t, nid, clr, ALL, polys_at=lambda L, g, x=x, y=y, r=r: [circle_pts(x, y, r + g)],
                                 bga=in_bga(x, y))
                self._add_hole(x, y, mm(t.GetDrillValue()) / 2, nid, False, bga=in_bga(x, y))
            else:
                L = pcbnew.BOARD.GetStandardLayerName(t.GetLayer())
                a, c, r = bxy(t.GetStart()), bxy(t.GetEnd()), mm(t.GetWidth()) / 2
                bga = in_bga(*a) and in_bga(*c)
                for kname, k in CLASSES.items():
                    g = BGA_CLR if bga else max(clr, k["clr"])
                    if L in RL:
                        mark(self.fixed[kname][RL.index(L)], poly_mask(capsule_pts(a, c, r + g + k["w"] / 2 + (k.get("margin", MARGIN) if bga else MARGIN))),
                             nid)
                    gv = max(g + k["vr"], k["vh"] + (BGA_HOLE if bga else HOLE_TRK)) + (k.get("margin", MARGIN) if bga else MARGIN)
                    mark(self.vfixed[kname], poly_mask(capsule_pts(a, c, r + gv)), nid)
        areas = [z for z in b.Zones() if z.GetIsRuleArea() and not z.GetZoneName().startswith("ACVOID_")]
        for fp in b.GetFootprints():
            areas += [z for z in fp.Zones() if z.GetIsRuleArea()]
        for z in areas:                     # keep-outs (board and footprint rule areas)
            if not (z.GetDoNotAllowTracks() or z.GetDoNotAllowVias()):
                continue
            ol = z.Outline()
            poly = [bxy(ol.CVertex(i)) for i in range(ol.TotalVertices())]
            for kname, k in CLASSES.items():
                if z.GetDoNotAllowTracks():
                    for li, L in enumerate(RL):
                        if z.IsOnLayer(LID[L]):
                            m = poly_mask(poly)
                            if m:
                                x0, y0, mk = m
                                n = int(math.ceil((k["w"] / 2 + MARGIN) / G)) + 1
                                mk = ndimage.binary_dilation(np.pad(mk, n), iterations=n)
                                x0, y0 = x0 - n, y0 - n
                                if x0 < 0 or y0 < 0:
                                    mk = mk[max(0, -y0):, max(0, -x0):]
                                    x0, y0 = max(0, x0), max(0, y0)
                                mark(self.fixed[kname][li], (x0, y0, mk), BLOCK)
                if z.GetDoNotAllowVias() and any(z.IsOnLayer(LID[L]) for L in ALL):
                    m = poly_mask(poly)
                    if m:
                        x0, y0, mk = m
                        n = int(math.ceil((k["vr"] + MARGIN) / G)) + 1
                        mk = ndimage.binary_dilation(np.pad(mk, n), iterations=n)
                        x0, y0 = x0 - n, y0 - n
                        if x0 < 0 or y0 < 0:
                            mk = mk[max(0, -y0):, max(0, -x0):]
                            x0, y0 = max(0, x0), max(0, y0)
                        mark(self.vfixed[kname], (x0, y0, mk), BLOCK)
        for z in b.Zones():                 # L4 plane polygons: In3 routing only outside them
            if z.GetIsRuleArea() or not any(z.IsOnLayer(LID[L]) for L in RL):
                continue
            if not z.IsOnLayer(pcbnew.In3_Cu) or z.GetNetname() == "GND":
                raise RuntimeError(f"unexpected copper zone on a signal layer: {z.GetZoneName()}")
            ol = z.Outline()
            poly = [bxy(ol.CVertex(i)) for i in range(ol.TotalVertices())]
            for kname, k in CLASSES.items():
                x0, y0, mk = poly_mask(poly)
                n = int(math.ceil((zones.ZONE_CLR + k["w"] / 2 + MARGIN) / G)) + 1
                mk = ndimage.binary_dilation(np.pad(mk, n), iterations=n)
                x0, y0 = x0 - n, y0 - n
                if x0 < 0 or y0 < 0:
                    mk = mk[max(0, -y0):, max(0, -x0):]
                    x0, y0 = max(0, x0), max(0, y0)
                mark(self.fixed[kname][RL.index("In3.Cu")], (x0, y0, mk), BLOCK)
        yy, xx = np.mgrid[0:NY, 0:NX]
        X, Y = xx * G, yy * G
        dedge = np.minimum(np.minimum(X, BW - X), np.minimum(Y, BH - Y))
        for kname, k in CLASSES.items():
            for li in range(NL):
                self.fixed[kname][li][dedge < EDGE + k["w"] / 2 + MARGIN] = BLOCK
            self.vfixed[kname][dedge < EDGE + k["vr"] + MARGIN] = BLOCK
            x0, y0, x1, y1 = CAGE_FCU
            self.fixed[kname][0][(X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)] = BLOCK
            x0, y0, x1, y1 = BGA           # ball field: no new vias, no outer-layer tracks; L3 channels ok,
            inb = (X >= x0) & (X <= x1) & (Y >= y0) & (Y <= y1)     # L4 is the CORE plane under the balls
            for L in ("F.Cu", "In3.Cu", "B.Cu"):
                self.fixed[kname][RL.index(L)][inb] = BLOCK
            self.vfixed[kname][inb] = BLOCK
        self._reserve_bga_escapes()
        self.plane, self.plane_area = {}, {}
        self.plane["GND"] = self.plane_area["GND"] = np.ones((NY, NX), np.uint8)
        for name, poly, _ in zones.L4_PLANES:
            m, a = np.zeros((NY, NX), np.uint8), np.zeros((NY, NX), np.uint8)
            x0, y0, mk = poly_mask(poly)
            a[y0:y0 + mk.shape[0], x0:x0 + mk.shape[1]] = mk
            mk = ndimage.binary_erosion(mk, iterations=int(0.5 / G))   # new vias 0.5 mm inside the polygon
            m[y0:y0 + mk.shape[0], x0:x0 + mk.shape[1]] = mk
            self.plane[name], self.plane_area[name] = m, a

    def _reserve_bga_escapes(self):
        """the fan-out vias just outside the BGA field sit at 0.5 mm pitch: nothing passes between them, so
        each keeps a radial ESC_LEN stub of free raster (on every layer) for its own net"""
        x0, y0, x1, y1 = BGA
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
        for t in self.b.GetTracks():
            if t.GetClass() != "PCB_VIA" or t.GetNetname() in ("GND", "0V9_CORE", "0V9_AQ") or not t.GetNetCode():
                continue
            x, y = bxy(t.GetPosition())
            dx, dy = max(x0 - x, 0, x - x1), max(y0 - y, 0, y - y1)
            if not (0 < max(dx, dy) < 1.5):
                continue
            ux = (1 if x > x1 else -1) if dx > 0 else 0
            uy = (1 if y > y1 else -1) if dy > 0 else 0
            n = math.hypot(ux, uy)
            end = (x + ux * ESC_LEN / n, y + uy * ESC_LEN / n)
            for li in range(NL):            # other nets keep off the escape vias like off pins
                mark(self.prox[li], poly_mask(circle_pts(x, y, mm(t.GetWidth(pcbnew.F_Cu)) / 2 + PROX)), t.GetNetCode())
            for kn, k in CLASSES.items():
                m = poly_mask(capsule_pts((x, y), end, k["w"] / 2 + k["clr"] + MARGIN))
                for li in range(NL):
                    claim(self.fixed[kn][li], m, t.GetNetCode())
                claim(self.vfixed[kn], m, t.GetNetCode())

    # ------------------------------------------------------------ connectivity of the board's own copper
    def components(self, net):
        """connected copper islands of one net: list of (mask[3,NY,NX] on the routing layers, on plane?)"""
        nid = self.netid[net]
        img = np.zeros((6, NY, NX), bool)
        multi = []
        for p in self.b.GetPads():
            if p.GetNetCode() != nid:
                continue
            for L in ALL:
                if p.IsOnLayer(LID[L]) and p.FlashLayer(LID[L]):
                    for poly in self._grow(p, L, 0.0):
                        paint(img[ALL.index(L)], poly_mask(poly))
            if p.GetDrillSize().x > 0:
                multi.append(bxy(p.GetPosition()))
        for t in self.b.GetTracks():
            if t.GetNetCode() != nid:
                continue
            if t.GetClass() == "PCB_VIA":
                x, y = bxy(t.GetPosition())
                m = poly_mask(circle_pts(x, y, mm(t.GetWidth(pcbnew.F_Cu)) / 2))
                for li in range(6):
                    paint(img[li], m)
                multi.append((x, y))
            else:
                L = pcbnew.BOARD.GetStandardLayerName(t.GetLayer())
                paint(img[ALL.index(L)], poly_mask(capsule_pts(bxy(t.GetStart()), bxy(t.GetEnd()), mm(t.GetWidth()) / 2)))
        lab = np.zeros((6, NY, NX), np.int32)
        base, parent = 0, {}
        for li in range(6):
            l, n = ndimage.label(img[li], structure=np.ones((3, 3)))
            lab[li] = np.where(l > 0, l + base, 0)
            for k in range(base + 1, base + n + 1):
                parent[k] = k
            base += n

        def find(a):
            while parent[a] != a:
                parent[a] = parent[parent[a]]
                a = parent[a]
            return a

        def union(a, c):
            a, c = find(a), find(c)
            if a != c:
                parent[c] = a
        plane = self.plane_area.get(net)
        PLANE = -7
        parent[PLANE] = PLANE
        for (x, y) in multi:
            i, j = int(round(x / G)), int(round(y / G))
            ls = [lab[li, j, i] for li in range(6) if lab[li, j, i]]
            for a in ls[1:]:
                union(ls[0], a)
            if plane is not None and ls and plane[j, i]:
                union(PLANE, ls[0])
        groups = {}
        for li, L in enumerate(ALL):
            if L not in RL:
                continue
            for k in np.unique(lab[li]):
                if k:
                    groups.setdefault(find(k), []).append((RL.index(L), k))
        comps = []
        for root, parts in groups.items():
            m = np.zeros((NL, NY, NX), np.uint8)
            for (ri, k) in parts:
                m[ri][lab[ALL.index(RL[ri])] == k] = 1
            comps.append((m, root == find(PLANE)))
        return comps

    # ------------------------------------------------------------ search
    def search(self, net, k, src, dst=None, plane=None, window=None, soft=0.0):
        nid = self.netid[net]
        kn = k["name"]
        ys, xs = np.nonzero(src.any(axis=0))
        if dst is not None:
            ty, tx = np.nonzero(dst.any(axis=0))
            t = (int(tx.min()), int(ty.min()), int(tx.max()), int(ty.max()))
        else:
            t = (0, 0, NX - 1, NY - 1)
        if window is None:
            bx0, by0, bx1, by1 = 0, 0, NX - 1, NY - 1
        else:
            m = int(window / G)
            bx0, by0 = max(0, min(xs.min(), t[0]) - m), max(0, min(ys.min(), t[1]) - m)
            bx1, by1 = min(NX - 1, max(xs.max(), t[2]) + m), min(NY - 1, max(ys.max(), t[3]) + m)
        out = np.zeros(400000, np.int32)
        lc = np.array(LCOST, np.float32)
        la = np.array(k["allow"], np.uint8)
        n = self.lib.route(NX, NY, NL, _ptr(self.fixed[kn]), _ptr(self.rc[kn]), _ptr(self.rx[kn]),
                           _ptr(self.vfixed[kn]), _ptr(self.vrc[kn]), _ptr(self.vrx[kn]), _ptr(self.hrc[kn]), nid,
                           _ptr(src), _ptr(dst), _ptr(plane), _ptr(lc), _ptr(la), VIA_COST, soft,
                           int(bx0), int(by0), int(bx1), int(by1), *t, _ptr(self.prox), PROX_COST, _ptr(out),
                           len(out))
        if n <= 0:
            return None
        return [int(s) for s in out[:n]]

    def find(self, net, k, src, dst=None, plane=None):
        for win in (3.0, 10.0, None):
            p = self.search(net, k, src, dst, plane, window=win)
            if p:
                return p
        return None

    def to_geometry(self, net, k, path):
        """string-pull the cell path into segments + vias"""
        nid = self.netid[net]
        kn = k["name"]
        HWn = NX * NY
        end_via = path[-1] == -1
        if end_via:
            path = path[:-1]
        st = [(s // HWn, (s % HWn) % NX, (s % HWn) // NX) for s in path]
        runs, cur = [], [st[0]]
        for s in st[1:]:
            if s[0] != cur[-1][0]:
                runs.append(cur)
                cur = [s]
            else:
                cur.append(s)
        runs.append(cur)
        segs, vias = [], []
        for ri, run in enumerate(runs):
            li = run[0][0]
            fx, rc, rx = self.fixed[kn][li], self.rc[kn][li], self.rx[kn][li]
            pts = [(run[0][1], run[0][2])]
            i = 0
            while i < len(run) - 1:
                j = len(run) - 1
                while j > i + 1 and not self.lib.los(NX, NY, _ptr(fx), _ptr(rc), _ptr(rx), nid, float(run[i][1]),
                                                     float(run[i][2]), float(run[j][1]), float(run[j][2])):
                    j -= 1
                pts.append((run[j][1], run[j][2]))
                i = j
            for a, c in zip(pts, pts[1:]):
                segs.append((RL[li], (a[0] * G, a[1] * G), (c[0] * G, c[1] * G)))
            if ri < len(runs) - 1:
                vias.append((run[-1][1] * G, run[-1][2] * G))
        if end_via:
            vias.append((st[-1][1] * G, st[-1][2] * G))
        return segs, vias

    # ------------------------------------------------------------ router copper bookkeeping
    # ------------------------------------------------------------ router copper -> rasters
    def commit(self, net, k, segs, vias):
        """mark a new connection's copper into every class raster (as fixed copper from now on)"""
        nid = self.netid[net]
        for kn, kk in CLASSES.items():
            g = max(k["clr"], kk["clr"])
            gv = max(g + kk["vr"], kk["vh"] + HOLE_TRK) + MARGIN
            for (L, a, c) in segs:
                mark(self.fixed[kn][RL.index(L)], poly_mask(capsule_pts(a, c, k["w"] / 2 + g + kk["w"] / 2 + MARGIN)),
                     nid)
                mark(self.vfixed[kn], poly_mask(capsule_pts(a, c, k["w"] / 2 + gv)), nid)
            for (x, y) in vias:
                m = poly_mask(circle_pts(x, y, max(k["vr"] + g, k["vh"] + HOLE_TRK) + kk["w"] / 2 + MARGIN))
                for li in range(NL):
                    mark(self.fixed[kn][li], m, nid)
                mark(self.vfixed[kn], poly_mask(circle_pts(x, y, max(k["vr"] + g + kk["vr"], k["vh"] + HOLE_TRK + kk["vr"],
                                                                     kk["vh"] + HOLE_TRK + k["vr"]) + MARGIN)), nid)
                mark(self.vfixed[kn], poly_mask(circle_pts(x, y, k["vh"] + kk["vh"] + HOLE_HOLE + MARGIN)), BLOCK)
        rec = self.routes.setdefault(net, {"segs": [], "vias": [], "w": k["w"], "vd": k["vd"], "drill": k["drill"]})
        rec.setdefault("parts", []).append({"cls": k["name"], "w": k["w"], "vd": k["vd"], "drill": k["drill"], "segs": segs,
                                            "vias": vias})


def fine_pitch_pads(board, pitch=0.65):
    """pads whose nearest neighbour on the same footprint is closer than `pitch` (QFN, USB-C)"""
    out = set()
    for fp in board.GetFootprints():
        ps = [(p, bxy(p.GetPosition())) for p in fp.Pads() if p.IsOnCopperLayer()]
        for p, (x, y) in ps:
            if any(q is not p and math.hypot(x - u, y - v) < pitch for q, (u, v) in ps):
                out.add((fp.GetReference(), p.GetNumber()))
    return out


def plan(r, board, nets):
    """connections: per net, the minimum spanning tree over its copper islands (or island -> plane).
    Each entry: (key, net, a, b|None); routed in key order: fine-pitch pins first, test points last,
    otherwise shortest first."""
    fine = fine_pitch_pads(board)
    conns, comps = [], {}
    for net in nets:
        cs = r.components(net)
        comps[net] = cs
        info = []
        for m, onplane in cs:
            ys, xs = np.nonzero(m.any(axis=0))
            sel = np.linspace(0, len(xs) - 1, min(len(xs), 64)).astype(int)
            info.append((np.column_stack([xs[sel], ys[sel]]) * G, onplane))
        refs = [(p.GetParentFootprint().GetReference(), p.GetNumber(), bxy(p.GetPosition()))
                for p in board.GetPads() if p.GetNetname() == net]

        def flags(i):
            pts = info[i][0]
            near = [ref for ref, num, (x, y) in refs
                    if np.min(np.hypot(pts[:, 0] - x, pts[:, 1] - y)) < 0.3]
            fin = any((ref, num) in fine for ref, num, (x, y) in refs
                      if np.min(np.hypot(pts[:, 0] - x, pts[:, 1] - y)) < 0.3)
            tp = bool(near) and all(n.startswith("TP") for n in near)
            return fin, tp
        if net in MST_PLANE:
            # small L4 polygon: spanning tree over the islands plus the plane as node P (an island far from the
            # polygon joins its nearest island instead of running all the way to the plane)
            n = len(info)
            dpl = ndimage.distance_transform_edt(r.plane[net] == 0) * G
            dP = [0.0 if onp else float(np.min(dpl[np.clip((pts[:, 1] / G).round().astype(int), 0, NY - 1),
                                                np.clip((pts[:, 0] / G).round().astype(int), 0, NX - 1)]))
                  for pts, onp in info]
            inT = {i for i in range(n) if info[i][1]} | {"P"}
            while len(inT) < n + 1:
                best = None
                for j in range(n):
                    if j in inT:
                        continue
                    for i in inT:
                        dd = dP[j] if i == "P" else float(np.min(np.hypot(
                            info[i][0][:, None, 0] - info[j][0][None, :, 0], info[i][0][:, None, 1] - info[j][0][None, :, 1])))
                        if best is None or dd < best[0]:
                            best = (dd, i, j)
                dist, i, j = best
                inT.add(j)
                fj, tj = flags(j)
                if i == "P":
                    conns.append(((0 if fj else 1, SIGFIRST[cls_of(net)["name"]], 1 if tj else 0, dist), net, j, None))
                else:
                    fi, ti = flags(i)
                    conns.append(((0 if (fi or fj) else 1, SIGFIRST[cls_of(net)["name"]], 1 if (ti or tj) else 0, dist),
                                  net, j, i))
            continue
        if net in r.plane:
            for i, (pts, onplane) in enumerate(info):
                if not onplane:
                    fin, tp = flags(i)
                    conns.append(((0 if fin else 1, SIGFIRST[cls_of(net)["name"]], 1 if tp else 0, 0.0), net, i, None))
            continue
        n = len(info)
        if n < 2:
            continue
        d = np.full((n, n), np.inf)
        for i in range(n):
            for j in range(i + 1, n):
                a, c = info[i][0], info[j][0]
                d[i, j] = d[j, i] = np.min(np.hypot(a[:, None, 0] - c[None, :, 0], a[:, None, 1] - c[None, :, 1]))
        inT, edges = {0}, []
        while len(inT) < n:
            best = min(((d[i, j], i, j) for i in inT for j in range(n) if j not in inT))
            edges.append(best)
            inT.add(best[2])
        for (dist, i, j) in edges:
            fi, ti = flags(i)
            fj, tj = flags(j)
            conns.append(((0 if (fi or fj) else 1, SIGFIRST[cls_of(net)["name"]], 1 if (ti or tj) else 0, float(dist)),
                          net, i, j))
    conns.sort(key=lambda c: c[0])
    return conns, comps


def run(board, only=None, rounds=1):
    r = Router(board)
    nets = sorted({p.GetNetname() for p in board.GetPads() if p.GetNetname() and
                   not p.GetNetname().startswith("unconnected-")})
    if only:
        nets = [n for n in nets if n in only]
    t = time.time()
    conns, comps = plan(r, board, nets)
    print(f"gridroute: {len(conns)} connections planned in {time.time() - t:.0f} s", flush=True)
    snap = {kn: (r.fixed[kn].copy(), r.vfixed[kn].copy()) for kn in CLASSES}

    def route_once(seq, reset=True):
        if reset:
            for kn in CLASSES:
                r.fixed[kn][...] = snap[kn][0]
                r.vfixed[kn][...] = snap[kn][1]
            r.routes, r.fails = {}, []
        # per net: union-find over islands; group copper = islands + routed copper (flat index lists)
        parent = {}
        copper = {}

        def find(key):
            while parent[key] != key:
                parent[key] = parent[parent[key]]
                key = parent[key]
            return key
        for net, cs in comps.items():
            for i, (m, _) in enumerate(cs):
                parent[(net, i)] = (net, i)
                copper[(net, i)] = [np.flatnonzero(m)]

        def mask(key):
            a = np.zeros((NL, NY, NX), np.uint8)
            for idx in copper[key]:
                a.reshape(-1)[idx] = 1
            return a
        failed, lost = {}, []
        if reset:
            occupied.clear()
        bx0, by0, bx1, by1 = (int(round(v / G)) for v in BGA)
        outside = np.zeros((NL, NY, NX), np.uint8)       # ring just outside the ball field (BGA escape target)
        e0, e1 = int(1.2 / G), int(2.0 / G)
        outside[:, by0 - e1:by1 + e1 + 1, bx0 - e1:bx1 + e1 + 1] = 1
        outside[:, by0 - e0:by1 + e0 + 1, bx0 - e0:bx1 + e0 + 1] = 0
        t = time.time()
        for ci, (key, net, i, j) in enumerate(seq):
            k = cls_of(net)
            ga = find((net, i))
            if j is not None:
                gb = find((net, j))
                if ga == gb:
                    continue
            src = mask(ga)
            path, used = None, k
            for kk in [k] + [CLASSES[f] for f in FALLBACK.get(k["name"], [])]:
                path = r.find(net, kk, src, dst=mask(gb) if j is not None else None,
                              plane=r.plane.get(net) if j is None else None)
                if path:
                    used = kk
                    break
            if not path and j is not None and not src[:, by0:by1 + 1, bx0:bx1 + 1].any():
                if mask(gb)[:, by0:by1 + 1, bx0:bx1 + 1].any():             # the trapped end is the other one
                    ga, gb = gb, ga
                    src = mask(ga)
            if not path and src[:, by0:by1 + 1, bx0:bx1 + 1].any():       # island in the ball field: escape first
                kb = CLASSES["bga"]
                far = outside & (r.fixed["sig"] == 0).astype(np.uint8)
                p0 = r.search(net, kb, src, dst=far, window=2.5)
                if DEBUG:
                    print("bga escape", net, bool(p0), flush=True)
                if p0:
                    segs, vias = r.to_geometry(net, kb, p0)
                    r.commit(net, kb, segs, vias)
                    new = np.zeros((NL, NY, NX), bool)
                    for (L, a, c) in segs:
                        paint(new[RL.index(L)], poly_mask(capsule_pts(a, c, kb["w"] / 2)))
                    copper[ga].append(np.flatnonzero(new))
                    src = mask(ga)
                    for kk in [k] + [CLASSES[f] for f in FALLBACK.get(k["name"], [])]:
                        path = r.find(net, kk, src, dst=mask(gb) if j is not None else None,
                                      plane=r.plane.get(net) if j is None else None)
                        if path:
                            used = kk
                            break
            if not path:
                failed[net] = failed.get(net, 0) + 1
                lost.append((net, i, j))
                ys, xs = np.nonzero(src.any(axis=0))
                r.fails.append((net, round(float(xs.mean()) * G, 2), round(float(ys.mean()) * G, 2)))
                continue
            segs, vias = r.to_geometry(net, used, path)
            r.commit(net, used, segs, vias)
            new = np.zeros((NL, NY, NX), bool)
            for (L, a, c) in segs:
                paint(new[RL.index(L)], poly_mask(capsule_pts(a, c, used["w"] / 2)))
            for (x, y) in vias:
                m = poly_mask(circle_pts(x, y, used["vd"] / 2))
                for li in range(NL):
                    paint(new[li], m)
            copper[ga].append(np.flatnonzero(new))
            near = np.zeros((NL, NY, NX), bool)            # what this connection occupies (for blame)
            for (L, a, c) in segs:
                paint(near[RL.index(L)], poly_mask(capsule_pts(a, c, used["w"] / 2 + BLAME)))
            for (x, y) in vias:
                m = poly_mask(circle_pts(x, y, used["vd"] / 2 + BLAME))
                for li in range(NL):
                    paint(near[li], m)
            occupied[(net, i, j)] = np.flatnonzero(near)
            if j is not None:
                copper[ga] += copper.pop(gb)
                parent[gb] = ga
        print(f"gridroute: {len(seq)} connections in {time.time() - t:.0f} s; unrouted {sum(failed.values())}: "
              f"{failed}", flush=True)
        return failed, lost



    occupied = {}

    def probe(net, i, j):
        """the path this connection would take on the board without any router copper"""
        k = cls_of(net)
        src = comps[net][i][0]
        dst = comps[net][j][0] if j is not None else None
        for kk in [k] + [CLASSES[f] for f in FALLBACK.get(k["name"], [])] + [CLASSES["bga"]]:
            p = r.search(net, kk, src, dst=dst, plane=r.plane.get(net) if j is None else None, window=None)
            if p:
                return np.array([c for c in p if c >= 0], np.int64)
        return None

    seq, best = list(conns), None
    for rnd in range(rounds):
        failed, lost = route_once(seq)
        n = sum(failed.values())
        if best is None or n < best[0]:
            best = (n, r.routes, list(r.fails), dict(failed))
        if not n or rnd == rounds - 1:
            break
        # blame: move each lost connection in front of the earliest connection lying on its ideal path
        occ = dict(occupied)
        for kn in CLASSES:
            r.fixed[kn][...] = snap[kn][0]
            r.vfixed[kn][...] = snap[kn][1]
        pos = {(c[1], c[2], c[3]): n_ for n_, c in enumerate(seq)}
        moves = []
        for cid in lost:
            p = probe(*cid)
            blockers = [b for b, cells in occ.items() if p is not None and np.intersect1d(p, cells).size]
            moves.append((cid, min((pos[b] for b in blockers), default=0)))
        for cid, at in moves:
            c = next(c for c in seq if (c[1], c[2], c[3]) == cid)
            seq.remove(c)
            at = min(at, len(seq))
            seq.insert(at, c)
            pos = {(c[1], c[2], c[3]): n_ for n_, c in enumerate(seq)}
    n, routes, fails, failed = best
    print(f"gridroute: best round: unrouted {n}", flush=True)

    def rebuild(routes):
        """rasters = pre-routed copper + the given router copper"""
        for kn in CLASSES:
            r.fixed[kn][...] = snap[kn][0]
            r.vfixed[kn][...] = snap[kn][1]
        r.routes = {}
        for net, rec in routes.items():
            for part in rec["parts"]:
                r.commit(net, CLASSES[part["cls"]], part["segs"], part["vias"])

    def near_cells(rec):
        near = np.zeros((NL, NY, NX), bool)
        for part in rec["parts"]:
            for (L, a, c) in part["segs"]:
                paint(near[RL.index(L)], poly_mask(capsule_pts(a, c, part["w"] / 2 + BLAME)))
            for (x, y) in part["vias"]:
                m = poly_mask(circle_pts(x, y, part["vd"] / 2 + BLAME))
                for li in range(NL):
                    paint(near[li], m)
        return np.flatnonzero(near)

    # repair: rip up the failed net and the nets on its ideal path, route them again (failed net first);
    # keep the result if the total did not get worse
    tried = set()
    for it in range(REPAIR_ITERS):
        if not n:
            break
        fnet = next((f for f in failed if f not in tried), None)
        if fnet is None:
            break
        tried.add(fnet)
        rebuild({})
        probes = [probe(net, i, j) for (key, net, i, j) in conns if net == fnet]
        probes = [q for q in probes if q is not None]
        cells = np.unique(np.concatenate(probes)) if probes else np.zeros(0, np.int64)
        blockers = [o for o, rec in routes.items() if o != fnet and np.intersect1d(cells, near_cells(rec)).size]
        if len(blockers) > REPAIR_MAX_NETS:
            print(f"gridroute: repair {fnet}: {len(blockers)} blockers, skipped", flush=True)
            continue
        keep = {o: rec for o, rec in routes.items() if o != fnet and o not in blockers}
        rebuild(keep)
        r.fails = [f for f in fails if f[0] not in blockers and f[0] != fnet]
        sub = [c for c in conns if c[1] == fnet] + [c for c in conns if c[1] in blockers]
        f2, _ = route_once(sub, reset=False)
        others = {k_: v for k_, v in failed.items() if k_ not in blockers and k_ != fnet}
        n2 = sum(others.values()) + sum(f2.values())
        print(f"gridroute: repair {fnet} (ripped {len(blockers)}): unrouted {n} -> {n2}", flush=True)
        if n2 <= n:
            n, routes, fails, failed = n2, dict(r.routes), list(r.fails), {**others, **f2}
            tried = {t for t in tried if t in failed}
    r.routes, r.fails = routes, fails
    print(f"gridroute: final: unrouted {n}: {failed}", flush=True)
    return r, failed


def signature(board):
    """fingerprint of the pre-routed copper the routes were made for (pads, tracks, vias)"""
    import hashlib
    items = sorted(f"{p.GetParentFootprint().GetReference()}.{p.GetNumber()}:{p.GetNetname()}:{p.GetPosition().x}:"
                   f"{p.GetPosition().y}" for p in board.GetPads())
    items += sorted(f"{t.GetNetname()}:{t.GetLayer()}:{t.GetStart().x}:{t.GetStart().y}:{t.GetEnd().x}:{t.GetEnd().y}:"
                    f"{t.GetWidth(pcbnew.F_Cu) if t.GetClass() == 'PCB_VIA' else t.GetWidth()}"
                    for t in board.GetTracks())
    return hashlib.sha256("\n".join(items).encode()).hexdigest()[:16]


def main(src, out=OUT, rounds=int(os.environ.get("GR_ROUNDS", 8))):
    board = pcbnew.LoadBoard(str(src))
    sig = signature(board)
    r, failed = run(board, rounds=rounds)
    tracks, vias = [], []
    for n, rec in sorted(r.routes.items()):
        for part in rec["parts"]:
            tracks += [[n, L, round(a[0], 4), round(a[1], 4), round(c[0], 4), round(c[1], 4), part["w"]]
                       for (L, a, c) in part["segs"]]
            vias += [[n, round(x, 4), round(y, 4), part["vd"], part["drill"]] for (x, y) in part["vias"]]
    print(f"gridroute: {len(tracks)} segments, {len(vias)} vias")
    Path(out).write_text(json.dumps({"board": sig, "tracks": tracks, "vias": vias, "unrouted": failed, "fails": r.fails},
                                    indent=0) + "\n")
    return failed


def apply(board, path=OUT):
    """add the saved grid routes to a board (pcb/lowspeed.py), then heal() their joints"""
    from pcbgeom import track, via
    if not Path(path).exists():
        return
    d = json.loads(Path(path).read_text())
    if d.get("board") != signature(board):
        raise RuntimeError(f"{path} was routed for a different pre-routed board: run `make -C hardware/rev2 route`")
    added = []
    for (n, L, x0, y0, x1, y1, w) in d["tracks"]:
        added += track(board, n, L, [(x0, y0), (x1, y1)], w) or []
    for (n, x, y, dd, dr) in d["vias"]:
        via(board, n, x, y, d=dd, drill=dr)
    print(f"gridroute: healed {heal(board, added)} joints", flush=True)


def heal(board, added, reach=0.35):
    """The router joins copper on its 0.05 mm raster; simplifying a path into straight segments can leave a joint
    a few um off what KiCad's connectivity counts as connected (a track end inside a via / pad / on another
    track's copper). Moving the end onto the via centre (as before) could collapse a short link segment and
    cut a T-junction, so ends are never moved: every router track end that is not inside same-net copper of its
    layer gets a link stub to the nearest such copper within `reach` (it stays inside the net's raster
    footprint), and an end inside a via gets a stub to the via centre."""
    from pcbgeom import track
    bynet = {}
    for t in board.GetTracks():
        rec = bynet.setdefault(t.GetNetname(), ([], []))
        if t.GetClass() == "PCB_VIA":
            rec[1].append((bxy(t.GetPosition()), mm(t.GetWidth(pcbnew.F_Cu)) / 2))
        else:
            rec[0].append((t, bxy(t.GetStart()), bxy(t.GetEnd()), t.GetLayer(), mm(t.GetWidth()) / 2))
    pads = {}
    for p in board.GetPads():
        pads.setdefault(p.GetNetname(), []).append(p)

    def proj(p, a, b):
        dx, dy = b[0] - a[0], b[1] - a[1]
        L2 = dx * dx + dy * dy
        u = 0.0 if L2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2))
        q = (a[0] + u * dx, a[1] + u * dy)
        return math.dist(p, q), q
    n_heal = 0
    for t in added:
        n = t.GetNetname()
        segs, vias = bynet.get(n, ([], []))
        L, hw = t.GetLayer(), mm(t.GetWidth()) / 2
        lname = board.GetLayerName(L)
        for e in (bxy(t.GetStart()), bxy(t.GetEnd())):
            hit = [(math.dist(e, c), c) for (c, r) in vias if math.dist(e, c) <= r - 1e-4]
            if hit:
                dmin, c = min(hit)
                if dmin > 1e-4:
                    track(board, n, lname, [e, c], 2 * hw)
                    n_heal += 1
                continue
            v = pcbnew.VECTOR2I(pcbnew.FromMM(e[0] + ORIGIN[0]), pcbnew.FromMM(e[1] + ORIGIN[1]))
            if any(p.IsOnLayer(L) and p.HitTest(v) for p in pads.get(n, ())):
                continue
            if any(o is not t and oL == L and proj(e, a, b)[0] <= ohw - 1e-4 for (o, a, b, oL, ohw) in segs):
                continue
            cand = [proj(e, a, b) for (o, a, b, oL, ohw) in segs if o is not t and oL == L]
            cand += [(math.dist(e, c), c) for (c, r) in vias]
            cand += [(math.dist(e, bxy(p.GetPosition())), bxy(p.GetPosition())) for p in pads.get(n, ())
                     if p.IsOnLayer(L)]
            cand = [c for c in cand if 1e-4 < c[0] <= reach]
            if cand:
                track(board, n, lname, [e, min(cand)[1]], 2 * hw)
                n_heal += 1
    return n_heal


if __name__ == "__main__":
    main(sys.argv[1], *(sys.argv[2:3] or [OUT]))
