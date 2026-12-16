#!/usr/bin/env python3
"""
OpenSFP-USB Rev 1.0 — Structured High-Speed & Parallel-Bus 6-Layer PCB Router
=============================================================================
Designed for reference-board routing quality (zero A* spaghetti):
  - Phase 0: Coupled 45-deg differential pairs for 10.3125G SFI, 20G USB 3.2
             Gen 2x2 (4 pairs + USB2), 4-lane XAUI (8 pairs), and 156.25MHz LVDS.
  - Phase 1: Deterministic 100%-planar parallel ribbon buses for the 45-signal
             WideLink GPIF III + SPI interface (Bank A on In2.Cu, Bank B on B.Cu)
             with uniform 45-deg mitered bus bends and zero trace crossings.
  - Phase 2: Dedicated heavy-copper power rails (VBUS_IN, VBUS_PROT, SW_*,
             buck output stubs + multi-via drops into In3.Cu split planes).
  - Phase 3: Plane net VIPPO/dogbone fanout (L2/L5 solid GND + L4 5x split power).
  - Phase 4: Turn-penalized 45-deg corridor router for remaining control/LED/
             SFP+ I2C/MDIO/QSPI/JTAG nets (with SFF-8431 cage belly keepout!).
  - Phase 5: Uniform GND stitching via fence + native KiCad 9 pcbnew.ZONE_FILLER.
"""

import heapq
import json
import math
import uuid
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

import numpy as np

from board_spec import (
    BOARD_H, BOARD_THICKNESS, BOARD_W, CORNER_R, STACKUP,
    Component, Pad, build_components_and_zones,
)

ROOT = Path(__file__).resolve().parent.parent.parent
KICAD_DIR = ROOT / "hardware" / "kicad"

GRID_RES = 0.10
GW = int(round(BOARD_W / GRID_RES)) + 1
GH = int(round(BOARD_H / GRID_RES)) + 1

LAYERS = ["F.Cu", "In2.Cu", "B.Cu"]
LAYER_IDX = {l: i for i, l in enumerate(LAYERS)}

VIA_DRILL = 0.18  # JLCPCB 6L standard VIPPO (0.18mm drill / 0.36mm pad)
VIA_SIZE = 0.36


def det_uuid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"opensfp-usb.k9.v2.{seed}"))


def point_in_poly(x: float, y: float, poly: List[Tuple[float, float]]) -> bool:
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        xi, yi = poly[i]
        xj, yj = poly[j]
        if ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / (yj - yi + 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def to_grid(x: float, y: float) -> Tuple[int, int]:
    gx = max(4, min(GW - 5, int(round(x / GRID_RES))))
    gy = max(4, min(GH - 5, int(round(y / GRID_RES))))
    return gx, gy


def from_grid(gx: int, gy: int) -> Tuple[float, float]:
    return round(gx * GRID_RES, 4), round(gy * GRID_RES, 4)


def chamfer_h_jog(x1: float, y1: float, x2: float, y2: float, jog_x: float) -> List[Tuple[float, float]]:
    """Build a crisp horizontal -> 45-deg -> horizontal polyline from (x1,y1) to (x2,y2)."""
    dy = y2 - y1
    if abs(dy) < 0.01:
        return [(x1, y1), (x2, y2)]
    ad = abs(dy)
    sgn = 1.0 if x2 >= x1 else -1.0
    # Ensure 45-deg transition stays strictly between x1 and x2
    jx1 = jog_x - sgn * ad / 2.0
    jx2 = jog_x + sgn * ad / 2.0
    if sgn > 0:
        if jx1 < x1 + 0.05:
            jx1 = x1 + 0.05
            jx2 = jx1 + ad
        if jx2 > x2 - 0.05:
            jx2 = x2 - 0.05
            jx1 = max(x1 + 0.05, jx2 - ad)
    else:
        if jx1 > x1 - 0.05:
            jx1 = x1 - 0.05
            jx2 = jx1 - ad
        if jx2 < x2 + 0.05:
            jx2 = x2 + 0.05
            jx1 = min(x1 - 0.05, jx2 + ad)
    return [(round(x1, 4), round(y1, 4)),
            (round(jx1, 4), round(y1, 4)),
            (round(jx2, 4), round(y2, 4)),
            (round(x2, 4), round(y2, 4))]


class MultiLayerRouter:
    """Structured High-Speed + Parallel-Bus + Turn-Penalized 3-Layer Router."""

    def __init__(self, components: List[Component], zones: List[Tuple[str, str, List[Tuple[float, float]]]]):
        self.components = components
        self.zones = zones
        self.comp_by_ref = {c.ref: c for c in components}

        net_set: Set[str] = {""}
        for c in components:
            for p in c.pads:
                if p.net:
                    net_set.add(p.net)
        for znet, _, _ in zones:
            net_set.add(znet)
        self.nets = [""] + sorted(n for n in net_set if n)
        self.net_id = {n: i for i, n in enumerate(self.nets)}

        self.owner = np.zeros((3, GH, GW), dtype=np.int32)
        self.hole_owner = np.zeros((GH, GW), dtype=np.int32)
        self.via_owner = np.zeros((GH, GW), dtype=np.int32)

        # Board edge keepout (0.55 mm margin)
        edge_c = int(math.ceil(0.55 / GRID_RES))
        self.owner[:, :edge_c, :] = -1
        self.owner[:, GH - edge_c:, :] = -1
        self.owner[:, :, :edge_c] = -1
        self.owner[:, :, GW - edge_c:] = -1

        # SFF-8431 Keepout under SFP+ cage forward belly (F.Cu X=89.5..118, plus B.Cu/In2.Cu forward X=91.5..118 so NO diagonal slashes under cage!)
        kx0, ky0 = to_grid(89.5, 15.8)
        kx1, ky1 = to_grid(BOARD_W - 0.6, 30.2)
        self.owner[0, ky0:ky1 + 1, kx0:kx1 + 1] = -1
        kx2, _ = to_grid(91.5, 15.8)
        self.owner[1, ky0:ky1 + 1, kx2:kx1 + 1] = -1
        self.owner[2, ky0:ky1 + 1, kx2:kx1 + 1] = -1

        self.tracks: List[Tuple[str, str, float, List[Tuple[float, float]]]] = []
        self.vias: List[Tuple[str, float, float, float, float]] = []

        self.net_pads: Dict[str, List[Tuple[float, float, str, str, Pad, Component]]] = defaultdict(list)
        for c in components:
            for p in c.pads:
                ax, ay = round(c.x + p.x, 4), round(c.y + p.y, 4)
                if p.net:
                    self.net_pads[p.net].append((ax, ay, c.side, p.pad_type, p, c))
                self._mark_pad(ax, ay, c.side, p)

        self.zone_polys: Dict[str, List[Tuple[str, List[Tuple[float, float]]]]] = defaultdict(list)
        for znet, zlayer, zpts in zones:
            self.zone_polys[znet].append((zlayer, zpts))

    def pad_pos(self, ref: str, num: str) -> Tuple[float, float]:
        c = self.comp_by_ref[ref]
        for p in c.pads:
            if p.num == num:
                return round(c.x + p.x, 4), round(c.y + p.y, 4)
        raise KeyError(f"Pad {ref}.{num} not found")

    def pad_pos_by_net(self, ref: str, net: str) -> Tuple[float, float]:
        c = self.comp_by_ref[ref]
        for p in c.pads:
            if p.net == net:
                return round(c.x + p.x, 4), round(c.y + p.y, 4)
        raise KeyError(f"Net {net} on {ref} not found")

    def _stamp_rect(self, grid: np.ndarray, cx: float, cy: float, hw: float, hh: float, nid: int):
        x0 = max(0, int(math.floor((cx - hw) / GRID_RES)))
        x1 = min(GW - 1, int(math.ceil((cx + hw) / GRID_RES)))
        y0 = max(0, int(math.floor((cy - hh) / GRID_RES)))
        y1 = min(GH - 1, int(math.ceil((cy + hh) / GRID_RES)))
        sub = grid[y0:y1 + 1, x0:x1 + 1]
        mask_free = (sub == 0)
        mask_other = (sub != 0) & (sub != nid)
        sub[mask_free] = nid
        sub[mask_other] = -1

    def _stamp_circle(self, grid: np.ndarray, cx: float, cy: float, r: float, nid: int):
        x0 = max(0, int(math.floor((cx - r) / GRID_RES)))
        x1 = min(GW - 1, int(math.ceil((cx + r) / GRID_RES)))
        y0 = max(0, int(math.floor((cy - r) / GRID_RES)))
        y1 = min(GH - 1, int(math.ceil((cy + r) / GRID_RES)))
        ys = np.arange(y0, y1 + 1)[:, None] * GRID_RES - cy
        xs = np.arange(x0, x1 + 1)[None, :] * GRID_RES - cx
        in_r = (xs * xs + ys * ys) <= (r * r)
        sub = grid[y0:y1 + 1, x0:x1 + 1]
        mask_free = in_r & (sub == 0)
        mask_other = in_r & (sub != 0) & (sub != nid)
        sub[mask_free] = nid
        sub[mask_other] = -1

    def _mark_pad(self, ax: float, ay: float, side: str, p: Pad):
        nid = self.net_id.get(p.net, -1) if p.net else -1
        fine = (min(p.w, p.h) <= 0.30)
        bga = (p.shape == "circle" and p.pad_type == "smd")
        clr = 0.115 if fine else (0.145 if bga else 0.170)
        if p.pad_type in ("thru_hole", "np_thru_hole"):
            r_pad = max(p.w, p.h) / 2.0 + 0.18
            for li in range(3):
                self._stamp_circle(self.owner[li], ax, ay, r_pad, nid)
            self._stamp_circle(self.hole_owner, ax, ay, max(p.drill / 2.0, max(p.w, p.h) / 2.0) + 0.24, -1)
            self._stamp_circle(self.via_owner, ax, ay, max(p.w, p.h) / 2.0 + 0.26, -1)
        else:
            li = 0 if side == "F" else 2
            self._stamp_rect(self.owner[li], ax, ay, p.w / 2.0 + clr, p.h / 2.0 + clr, nid)
            self._stamp_rect(self.via_owner, ax, ay, p.w / 2.0 + 0.25, p.h / 2.0 + 0.25, nid)

    def _mark_via(self, vx: float, vy: float, net: str):
        nid = self.net_id[net]
        r_cu = VIA_SIZE / 2.0 + 0.175
        for li in range(3):
            self._stamp_circle(self.owner[li], vx, vy, r_cu, nid)
        self._stamp_circle(self.via_owner, vx, vy, VIA_SIZE + 0.14, -1)
        self._stamp_circle(self.hole_owner, vx, vy, VIA_DRILL + 0.22, -1)

    def _mark_segment(self, layer: str, x1: float, y1: float, x2: float, y2: float, width: float, net: str):
        nid = self.net_id[net]
        li = LAYER_IDX[layer]
        r_cu = width / 2.0 + 0.160
        r_via = width / 2.0 + VIA_SIZE / 2.0 + 0.12
        dist = math.hypot(x2 - x1, y2 - y1)
        steps = max(1, int(math.ceil(dist / (GRID_RES * 0.65))))
        for s in range(steps + 1):
            t = s / steps
            x = x1 + (x2 - x1) * t
            y = y1 + (y2 - y1) * t
            self._stamp_circle(self.owner[li], x, y, r_cu, nid)
            self._stamp_circle(self.via_owner, x, y, r_via, nid)

    def can_place_via(self, vx: float, vy: float, net: str, allow_in_pad: bool = False, pad_side: str = "F") -> bool:
        if vx < 1.2 or vx > BOARD_W - 1.2 or vy < 1.2 or vy > BOARD_H - 1.2:
            return False
        gx, gy = to_grid(vx, vy)
        nid = self.net_id[net]
        if self.hole_owner[gy, gx] != 0:
            return False
        for _, ex, ey, ed, esz in self.vias:
            if math.hypot(vx - ex, vy - ey) < max((VIA_SIZE + esz) / 2.0 + 0.13, (VIA_DRILL + ed) / 2.0 + 0.24):
                return False
        r_chk = 3
        y0, y1 = max(0, gy - r_chk), min(GH, gy + r_chk + 1)
        x0, x1 = max(0, gx - r_chk), min(GW, gx + r_chk + 1)
        if not allow_in_pad:
            sub_v = self.via_owner[y0:y1, x0:x1]
            if np.any((sub_v != 0) & (sub_v != nid)):
                return False
            for li in range(3):
                sub_o = self.owner[li, y0:y1, x0:x1]
                if np.any((sub_o != 0) & (sub_o != nid)):
                    return False
        else:
            other_layers = (1, 2) if pad_side == "F" else (0, 1)
            for li in other_layers:
                sub_o = self.owner[li, max(0, gy - 1):min(GH, gy + 2), max(0, gx - 1):min(GW, gx + 2)]
                if np.any((sub_o != 0) & (sub_o != nid)):
                    return False
        return True

    def add_track(self, net: str, layer: str, width: float, pts: List[Tuple[float, float]]):
        clean = [pts[0]]
        for p in pts[1:]:
            if math.hypot(p[0] - clean[-1][0], p[1] - clean[-1][1]) < 1e-4:
                continue
            if len(clean) >= 2:
                x0, y0 = clean[-2]
                x1, y1 = clean[-1]
                x2, y2 = p
                if abs((x1 - x0) * (y2 - y1) - (y1 - y0) * (x2 - x1)) < 1e-5:
                    clean[-1] = p
                    continue
            clean.append(p)
        if len(clean) < 2:
            return
        self.tracks.append((net, layer, width, clean))
        for i in range(len(clean) - 1):
            self._mark_segment(layer, clean[i][0], clean[i][1], clean[i + 1][0], clean[i + 1][1], width, net)

    def add_via(self, net: str, vx: float, vy: float, drill: float = VIA_DRILL, size: float = VIA_SIZE):
        self.vias.append((net, round(vx, 4), round(vy, 4), drill, size))
        self._mark_via(vx, vy, net)

    def route_coupled_h_pair(
        self,
        net_p: str, net_n: str,
        p1: Tuple[float, float], n1: Tuple[float, float],
        p2: Tuple[float, float], n2: Tuple[float, float],
        layer: str, width: float, gap: float,
        jog_x: Optional[float] = None,
    ):
        """Route a crisp, tightly coupled horizontal differential pair with symmetric
        45-deg neck-in/neck-out and locked edge-to-edge coupling gap."""
        pitch = width + gap
        sgn_pair = 1.0 if p1[1] < n1[1] else -1.0  # +1 if P is above N, -1 if P is below N
        x_dir = 1.0 if p2[0] >= p1[0] else -1.0

        ym1 = (p1[1] + n1[1]) / 2.0
        ym2 = (p2[1] + n2[1]) / 2.0
        # Target coupled Ys near source & dest
        yp1_c = ym1 - sgn_pair * pitch / 2.0
        yn1_c = ym1 + sgn_pair * pitch / 2.0
        yp2_c = ym2 - sgn_pair * pitch / 2.0
        yn2_c = ym2 + sgn_pair * pitch / 2.0

        # Symmetric 45-deg neck-in from source pads to coupled spacing
        d_in = abs(yp1_c - p1[1])
        d_out = abs(yp2_c - p2[1])
        x_lead = 0.25
        span_x = abs(p2[0] - p1[0])
        if d_in + d_out + 2 * x_lead + abs(ym2 - ym1) > span_x - 0.15:
            # Very short segment (e.g. U4 -> C14 or C14 -> J2): direct crisp 45-deg coupled entry
            xm = (p1[0] + p2[0]) / 2.0 if jog_x is None else jog_x
            self.add_track(net_p, layer, width, chamfer_h_jog(p1[0], p1[1], p2[0], p2[1], xm))
            self.add_track(net_n, layer, width, chamfer_h_jog(n1[0], n1[1], n2[0], n2[1], xm))
            return

        x_in1 = p1[0] + x_dir * x_lead
        x_in2 = x_in1 + x_dir * d_in
        x_out2 = p2[0] - x_dir * x_lead
        x_out1 = x_out2 - x_dir * d_out

        # Centerline 45-deg transition between ym1 and ym2 (locked parallel!)
        dy = ym2 - ym1
        if abs(dy) < 0.01:
            pts_p = [p1, (x_in1, p1[1]), (x_in2, yp1_c), (x_out1, yp2_c), (x_out2, p2[1]), p2]
            pts_n = [n1, (x_in1, n1[1]), (x_in2, yn1_c), (x_out1, yn2_c), (x_out2, n2[1]), n2]
        else:
            xm = (x_in2 + x_out1) / 2.0 if jog_x is None else jog_x
            ad = abs(dy)
            # Offset inner/outer bend X by pitch * (sqrt(2)-1) ~ 0.414 * pitch for EXACT parallel 45-deg gap!
            miter_shift = pitch * 0.4142
            # Determine which trace is on the inside of the bend
            bend_down = (dy > 0)
            p_is_top = (sgn_pair > 0)
            # If bending down (+Y) moving right (+X): bottom trace (N) turns EARLIER by miter_shift/2, top (P) turns LATER!
            shift_p = (+miter_shift / 2.0 if (bend_down == p_is_top) else -miter_shift / 2.0) * x_dir
            shift_n = -shift_p

            xp_a = xm - x_dir * ad / 2.0 + shift_p
            xp_b = xm + x_dir * ad / 2.0 + shift_p
            xn_a = xm - x_dir * ad / 2.0 + shift_n
            xn_b = xm + x_dir * ad / 2.0 + shift_n

            pts_p = [p1, (x_in1, p1[1]), (x_in2, yp1_c), (xp_a, yp1_c), (xp_b, yp2_c), (x_out1, yp2_c), (x_out2, p2[1]), p2]
            pts_n = [n1, (x_in1, n1[1]), (x_in2, yn1_c), (xn_a, yn1_c), (xn_b, yn2_c), (x_out1, yn2_c), (x_out2, n2[1]), n2]

        self.add_track(net_p, layer, width, pts_p)
        self.add_track(net_n, layer, width, pts_n)

    def find_dogbone_via(self, ax: float, ay: float, side: str, net: str,
                         require_zone: Optional[str] = None,
                         prefer_vippo: bool = False) -> Optional[Tuple[float, float]]:
        if prefer_vippo:
            in_z = (not require_zone) or any(point_in_poly(ax, ay, zp) for _, zp in self.zone_polys.get(require_zone, []))
            if in_z and self.can_place_via(ax, ay, net, allow_in_pad=True, pad_side=side):
                return round(ax, 4), round(ay, 4)

        candidates = []
        for d in (0.45, 0.65, 0.90, 1.20, 1.55, 1.95):
            for dx, dy in ((0, -d), (0, d), (-d, 0), (d, 0), (d, d), (d, -d), (-d, d), (-d, -d)):
                candidates.append((ax + dx, ay + dy))

        for vx, vy in candidates:
            if require_zone:
                in_z = any(point_in_poly(vx, vy, zp) for _, zp in self.zone_polys.get(require_zone, []))
                if not in_z:
                    continue
            if self.can_place_via(vx, vy, net, allow_in_pad=False, pad_side=side):
                li = 0 if side == "F" else 2
                nid = self.net_id[net]
                stub_ok = True
                for s in range(1, 6):
                    sx = ax + (vx - ax) * s / 6.0
                    sy = ay + (vy - ay) * s / 6.0
                    gx, gy = to_grid(sx, sy)
                    ow = self.owner[li, gy, gx]
                    if ow != 0 and ow != nid:
                        stub_ok = False
                        break
                if stub_ok:
                    return round(vx, 4), round(vy, 4)

        in_z = (not require_zone) or any(point_in_poly(ax, ay, zp) for _, zp in self.zone_polys.get(require_zone, []))
        if in_z and self.can_place_via(ax, ay, net, allow_in_pad=True, pad_side=side):
            return round(ax, 4), round(ay, 4)
        return None

    def route_a_star(self, net: str,
                     src_pt: Tuple[float, float, int],
                     dst_pt: Tuple[float, float, int],
                     width: float,
                     preferred_layer: Optional[int] = None,
                     allow_vias: bool = True) -> bool:
        """Turn-penalized 3-layer 45-deg A* router (produces crisp straight corridors, no stair-stepping!)."""
        nid = self.net_id[net]
        sx, sy, sl = src_pt
        tx, ty, tl = dst_pt
        sgx, sgy = to_grid(sx, sy)
        tgx, tgy = to_grid(tx, ty)

        extra_steps = max(0, int(math.ceil((width / 2.0 - 0.072) / GRID_RES)))
        free_grid = (self.owner == 0) | (self.owner == nid)
        for _ in range(extra_steps):
            eroded = free_grid.copy()
            eroded[:, 1:-1, 1:-1] &= (
                free_grid[:, :-2, 1:-1] & free_grid[:, 2:, 1:-1] &
                free_grid[:, 1:-1, :-2] & free_grid[:, 1:-1, 2:]
            )
            free_grid = eroded
        free_grid[sl, sgy, sgx] = True
        free_grid[tl, tgy, tgx] = True
        via_ok = (self.via_owner == 0) & (self.hole_owner == 0) & free_grid[0] & free_grid[1] & free_grid[2]

        # State: (layer, gx, gy, dir_idx) where dir_idx 0..7 = heading, 8 = start
        moves = (
            (1, 0, 10), (-1, 0, 10), (0, 1, 10), (0, -1, 10),
            (1, 1, 14), (1, -1, 14), (-1, 1, 14), (-1, -1, 14),
        )
        start = (sl, sgx, sgy)
        goal = (tl, tgx, tgy)

        g_score: Dict[Tuple[int, int, int], int] = {start: 0}
        dir_at: Dict[Tuple[int, int, int], int] = {start: 8}
        came_from: Dict[Tuple[int, int, int], Tuple[int, int, int]] = {}
        dx0, dy0 = abs(tgx - sgx), abs(tgy - sgy)
        h0 = int(14 * max(dx0, dy0) + 6 * min(dx0, dy0))
        pq = [(h0, 0, start)]
        closed: Set[Tuple[int, int, int]] = set()
        expansions = 0
        MAX_EXP = 85000

        found = False
        while pq and expansions < MAX_EXP:
            _, cg, cur = heapq.heappop(pq)
            if cur in closed:
                continue
            closed.add(cur)
            expansions += 1
            if cur == goal:
                found = True
                break

            cl, cx, cy = cur
            cdir = dir_at[cur]
            layer_pen = 0 if (preferred_layer is None or cl == preferred_layer) else 5

            for di, (dx, dy, step_cost) in enumerate(moves):
                nx, ny = cx + dx, cy + dy
                if nx < 4 or nx >= GW - 4 or ny < 4 or ny >= GH - 4:
                    continue
                if not free_grid[cl, ny, nx]:
                    continue
                nxt = (cl, nx, ny)
                if nxt in closed:
                    continue
                # Strong turn penalty eliminates ugly A* jagged stairs -> crisp long straight runs!
                turn_pen = 0 if (cdir == 8 or cdir == di) else 8
                ng = cg + step_cost + layer_pen + turn_pen
                if ng < g_score.get(nxt, 10**9):
                    g_score[nxt] = ng
                    dir_at[nxt] = di
                    came_from[nxt] = cur
                    adx = abs(tgx - nx)
                    ady = abs(tgy - ny)
                    h = 14 * max(adx, ady) + 6 * min(adx, ady)
                    heapq.heappush(pq, (ng + h, ng, nxt))

            if allow_vias and via_ok[cy, cx]:
                for nl in (0, 1, 2):
                    if nl == cl:
                        continue
                    nxt = (nl, cx, cy)
                    if nxt in closed:
                        continue
                    ng = cg + 55
                    if ng < g_score.get(nxt, 10**9):
                        g_score[nxt] = ng
                        dir_at[nxt] = 8
                        came_from[nxt] = cur
                        adx = abs(tgx - cx)
                        ady = abs(tgy - cy)
                        h = 14 * max(adx, ady) + 6 * min(adx, ady)
                        heapq.heappush(pq, (ng + h, ng, nxt))

        if not found:
            return False

        path = []
        cur = goal
        while cur != start:
            path.append(cur)
            cur = came_from[cur]
        path.append(start)
        path.reverse()

        cur_layer = path[0][0]
        seg_pts: List[Tuple[float, float]] = [(sx, sy)]
        for idx in range(len(path)):
            pl, px, py = path[idx]
            rx, ry = from_grid(px, py)
            if pl != cur_layer:
                seg_pts.append((rx, ry))
                self.add_track(net, LAYERS[cur_layer], width, seg_pts)
                self.add_via(net, rx, ry)
                cur_layer = pl
                seg_pts = [(rx, ry)]
            else:
                if 0 < idx < len(path) - 1:
                    seg_pts.append((rx, ry))
        seg_pts.append((tx, ty))
        self.add_track(net, LAYERS[cur_layer], width, seg_pts)
        return True

    def route_all(self) -> List[str]:
        failed: List[str] = []
        routed_nets: Set[str] = set()
        bga_vippo_map: Dict[Tuple[str, float, float], Tuple[float, float]] = {}
        bga_refs = {"U1", "U2", "U4"}
        plane_net_set = {"GND", "+3V3_SYS", "+2V5_AUX", "+1V8_IO", "+1V1_FPGA", "+1V0_PHY"}

        # ==================================================================
        # PHASE 0A: 10.3125G SFI — Dead-Straight Coupled 100-Ohm Diff Pairs!
        # U4 col 11 -> C14..C17 -> straight through SFF-8431 rear cage gap -> J2!
        # ==================================================================
        sfi_pairs = [
            ("SFI_RX_N", "SFI_RX_P", "SFI_RX_N_C", "SFI_RX_P_C", "C14", "C15", "12", "13"),
            ("SFI_TX_P", "SFI_TX_N", "SFI_TX_P_C", "SFI_TX_N_C", "C16", "C17", "18", "19"),
        ]
        for np_a, nn_a, np_c, nn_c, cp_ref, cn_ref, jp_num, jn_num in sfi_pairs:
            # U4 -> C14..C17
            self.route_coupled_h_pair(
                np_a, nn_a,
                self.pad_pos_by_net("U4", np_a), self.pad_pos_by_net("U4", nn_a),
                self.pad_pos(cp_ref, "1"), self.pad_pos(cn_ref, "1"),
                "F.Cu", 0.140, 0.165,
            )
            # C14..C17 -> J2 Molex 74441-0010 rear row
            self.route_coupled_h_pair(
                np_c, nn_c,
                self.pad_pos(cp_ref, "2"), self.pad_pos(cn_ref, "2"),
                self.pad_pos("J2", jp_num), self.pad_pos("J2", jn_num),
                "F.Cu", 0.140, 0.165,
            )
            routed_nets.update([np_a, nn_a, np_c, nn_c])

        # ==================================================================
        # PHASE 0B: 4-Lane XAUI SERDES (8x 100-Ohm Coupled Diff Pairs!)
        # Lanes 0..2: 100% planar coupled pairs on F.Cu (0 vias!)
        # Lane 3: Coupled on F.Cu to C38..C41 -> twin vias -> In2.Cu into U4 col 2!
        # ==================================================================
        xaui_fcu_specs = [
            ("XAUI_TX0_P", "XAUI_TX0_N", "XAUI_TX0_P_C", "XAUI_TX0_N_C", "C26", "C27", True),
            ("XAUI_RX0_P_C", "XAUI_RX0_N_C", "XAUI_RX0_P", "XAUI_RX0_N", "C28", "C29", False),
            ("XAUI_TX1_P", "XAUI_TX1_N", "XAUI_TX1_P_C", "XAUI_TX1_N_C", "C30", "C31", True),
            ("XAUI_RX1_P_C", "XAUI_RX1_N_C", "XAUI_RX1_P", "XAUI_RX1_N", "C32", "C33", False),
            ("XAUI_TX2_P", "XAUI_TX2_N", "XAUI_TX2_P_C", "XAUI_TX2_N_C", "C34", "C35", True),
            ("XAUI_RX2_P_C", "XAUI_RX2_N_C", "XAUI_RX2_P", "XAUI_RX2_N", "C36", "C37", False),
        ]
        for u2_p, u2_n, u4_p, u4_n, cp, cn, is_tx in xaui_fcu_specs:
            # U2 -> Cap left pad (coupled 100-ohm F.Cu)
            self.route_coupled_h_pair(
                u2_p, u2_n,
                self.pad_pos_by_net("U2", u2_p), self.pad_pos_by_net("U2", u2_n),
                self.pad_pos(cp, "1"), self.pad_pos(cn, "1"),
                "F.Cu", 0.140, 0.165, jog_x=53.9,
            )
            # Cap right pad -> U4 col 0 (coupled 100-ohm F.Cu; bend cleanly at X=59.7 AFTER passing col 2 caps!)
            self.route_coupled_h_pair(
                u4_p, u4_n,
                self.pad_pos(cp, "2"), self.pad_pos(cn, "2"),
                self.pad_pos_by_net("U4", u4_p), self.pad_pos_by_net("U4", u4_n),
                "F.Cu", 0.140, 0.165, jog_x=(59.5 if is_tx else 59.85),
            )
            routed_nets.update([u2_p, u2_n, u4_p, u4_n])

        # Lane 3 (TX3± and RX3±): U2 -> Caps on F.Cu -> symmetric twin vias -> In2.Cu coupled to U4 col 2 VIPPO!
        xaui_l3_specs = [
            ("XAUI_TX3_P", "XAUI_TX3_N", "XAUI_TX3_P_C", "XAUI_TX3_N_C", "C38", "C39", 57.1),
            ("XAUI_RX3_P_C", "XAUI_RX3_N_C", "XAUI_RX3_P", "XAUI_RX3_N", "C40", "C41", 59.5),
        ]
        for u2_p, u2_n, u4_p, u4_n, cp, cn, via_x in xaui_l3_specs:
            self.route_coupled_h_pair(
                u2_p, u2_n,
                self.pad_pos_by_net("U2", u2_p), self.pad_pos_by_net("U2", u2_n),
                self.pad_pos(cp, "1"), self.pad_pos(cn, "1"),
                "F.Cu", 0.140, 0.165,
            )
            cp2 = self.pad_pos(cp, "2")
            cn2 = self.pad_pos(cn, "2")
            u4p_xy = self.pad_pos_by_net("U4", u4_p)
            u4n_xy = self.pad_pos_by_net("U4", u4_n)
            vp = (via_x, cp2[1])
            vn = (via_x, cn2[1])
            self.add_track(u4_p, "F.Cu", 0.140, [cp2, vp])
            self.add_track(u4_n, "F.Cu", 0.140, [cn2, vn])
            self.add_via(u4_p, vp[0], vp[1])
            self.add_via(u4_n, vn[0], vn[1])
            self.add_via(u4_p, u4p_xy[0], u4p_xy[1])
            self.add_via(u4_n, u4n_xy[0], u4n_xy[1])
            self.route_coupled_h_pair(u4_p, u4_n, vp, vn, u4p_xy, u4n_xy, "In2.Cu", 0.125, 0.155)
            routed_nets.update([u2_p, u2_n, u4_p, u4_n])

        # ==================================================================
        # PHASE 0C: USB 3.2 Gen 2x2 (4x 90-Ohm Coupled Diff Pairs + USB2!)
        # Symmetric top/bottom flow-through D1/D2 -> C10..C13 -> U1 col 0!
        # ==================================================================
        # Flow-through across D1 and D2 + TI-recommended center GND VIPPO via
        for dref in ("D1", "D2"):
            c = self.comp_by_ref[dref]
            pbn = {p.num: p for p in c.pads}
            for a_num, b_num in (("1", "10"), ("2", "9"), ("3", "8"), ("4", "7"), ("5", "6")):
                pa, pb = pbn[a_num], pbn[b_num]
                self.add_track(pa.net, "F.Cu", 0.140, [(round(c.x + pa.x, 4), round(c.y + pa.y, 4)),
                                                       (round(c.x + pb.x, 4), round(c.y + pb.y, 4))])
            self.add_via("GND", c.x, c.y)

        # Row A direct F.Cu coupled pairs: J1 -> D1 (SSTX1±) and J1 -> D2 (SSRX2±)
        self.route_coupled_h_pair(
            "USB_SSTX1_P", "USB_SSTX1_N",
            self.pad_pos("J1", "A2"), self.pad_pos("J1", "A3"),
            self.pad_pos("D1", "1"), self.pad_pos("D1", "2"),
            "F.Cu", 0.150, 0.145, jog_x=9.4,
        )
        self.route_coupled_h_pair(
            "USB_SSRX2_N", "USB_SSRX2_P",
            self.pad_pos("J1", "A10"), self.pad_pos("J1", "A11"),
            self.pad_pos("D2", "1"), self.pad_pos("D2", "2"),
            "F.Cu", 0.150, 0.145, jog_x=9.4,
        )
        # D1 -> C10/C11 -> U1 (SSTX1±) & D2 -> C12/C13 -> U1 (SSTX2±)
        self.route_coupled_h_pair(
            "USB_SSTX1_P", "USB_SSTX1_N",
            self.pad_pos("D1", "10"), self.pad_pos("D1", "9"),
            self.pad_pos("C10", "1"), self.pad_pos("C11", "1"),
            "F.Cu", 0.150, 0.145, jog_x=12.8,
        )
        self.route_coupled_h_pair(
            "USB_SSTX1_P_C", "USB_SSTX1_N_C",
            self.pad_pos("C10", "2"), self.pad_pos("C11", "2"),
            self.pad_pos_by_net("U1", "USB_SSTX1_P_C"), self.pad_pos_by_net("U1", "USB_SSTX1_N_C"),
            "F.Cu", 0.150, 0.145, jog_x=16.2,
        )
        self.route_coupled_h_pair(
            "USB_SSTX2_N", "USB_SSTX2_P",
            self.pad_pos("D2", "7"), self.pad_pos("D2", "6"),
            self.pad_pos("C12", "1"), self.pad_pos("C13", "1"),
            "F.Cu", 0.150, 0.145, jog_x=12.8,
        )
        self.route_coupled_h_pair(
            "USB_SSTX2_N_C", "USB_SSTX2_P_C",
            self.pad_pos("C12", "2"), self.pad_pos("C13", "2"),
            self.pad_pos_by_net("U1", "USB_SSTX2_N_C"), self.pad_pos_by_net("U1", "USB_SSTX2_P_C"),
            "F.Cu", 0.150, 0.145, jog_x=16.2,
        )
        # D1 -> U1 (SSRX1±) and D2 -> U1 (SSRX2±) — dead-straight coupled 90-ohm pairs on F.Cu!
        self.route_coupled_h_pair(
            "USB_SSRX1_P", "USB_SSRX1_N",
            self.pad_pos("D1", "7"), self.pad_pos("D1", "6"),
            self.pad_pos_by_net("U1", "USB_SSRX1_P"), self.pad_pos_by_net("U1", "USB_SSRX1_N"),
            "F.Cu", 0.150, 0.145, jog_x=15.0,
        )
        self.route_coupled_h_pair(
            "USB_SSRX2_N", "USB_SSRX2_P",
            self.pad_pos("D2", "10"), self.pad_pos("D2", "9"),
            self.pad_pos_by_net("U1", "USB_SSRX2_N"), self.pad_pos_by_net("U1", "USB_SSRX2_P"),
            "F.Cu", 0.150, 0.145, jog_x=15.0,
        )

        # Row B symmetric twin-via escape on In2.Cu: J1 B11/B10 -> D1 4/5 (SSRX1±) & J1 B3/B2 -> D2 4/5 (SSTX2±)
        rowb_pairs = [
            ("USB_SSRX1_P", "USB_SSRX1_N", "B11", "B10", "D1", "4", "5", 5.95, 5.40, 9.75, 10.25),
            ("USB_SSTX2_N", "USB_SSTX2_P", "B3",  "B2",  "D2", "4", "5", 5.95, 5.40, 9.75, 10.25),
        ]
        for np_u, nn_u, bp, bn, dref, dp, dn, vxp, vxn, dxp, dxn in rowb_pairs:
            jp_xy = self.pad_pos("J1", bp)
            jn_xy = self.pad_pos("J1", bn)
            dp_xy = self.pad_pos(dref, dp)
            dn_xy = self.pad_pos(dref, dn)
            v1p = (vxp, jp_xy[1])
            v1n = (vxn, jn_xy[1])
            v2p = (dxp, dp_xy[1])
            v2n = (dxn, dn_xy[1])
            self.add_track(np_u, "F.Cu", 0.140, [jp_xy, v1p])
            self.add_track(nn_u, "F.Cu", 0.140, [jn_xy, v1n])
            self.add_via(np_u, v1p[0], v1p[1])
            self.add_via(nn_u, v1n[0], v1n[1])
            self.add_via(np_u, v2p[0], v2p[1])
            self.add_via(nn_u, v2n[0], v2n[1])
            self.add_track(np_u, "F.Cu", 0.140, [v2p, dp_xy])
            self.add_track(nn_u, "F.Cu", 0.140, [v2n, dn_xy])
            self.route_coupled_h_pair(np_u, nn_u, v1p, v1n, v2p, v2n, "In2.Cu", 0.125, 0.145, jog_x=8.2)

        # USB 2.0 D+/D- (Row A straight coupled pair on F.Cu right through center gap between D1 and D2!)
        self.route_coupled_h_pair(
            "USB_D_P", "USB_D_N",
            self.pad_pos("J1", "A6"), self.pad_pos("J1", "A7"),
            self.pad_pos_by_net("U1", "USB_D_P"), self.pad_pos_by_net("U1", "USB_D_N"),
            "F.Cu", 0.145, 0.145, jog_x=14.0,
        )
        # Tie J1 Row B USB_D_P (B6) on B.Cu and USB_D_N (B7) on In2.Cu cleanly to A6/A7 (zero swap crossing!)
        for net_d, bpin, apin, vbx, tie_layer in [
            ("USB_D_P", "B6", "A6", 5.95, "B.Cu"),
            ("USB_D_N", "B7", "A7", 5.40, "In2.Cu"),
        ]:
            bp_xy = self.pad_pos("J1", bpin)
            ap_xy = self.pad_pos("J1", apin)
            vb = (vbx, bp_xy[1])
            va = (9.35 if net_d == "USB_D_P" else 9.85, ap_xy[1])
            self.add_track(net_d, "F.Cu", 0.130, [bp_xy, vb])
            self.add_via(net_d, vb[0], vb[1])
            self.add_via(net_d, va[0], va[1])
            self.add_track(net_d, tie_layer, 0.130, chamfer_h_jog(vb[0], vb[1], va[0], va[1], 7.6))

        routed_nets.update([
            "USB_SSTX1_P", "USB_SSTX1_N", "USB_SSTX1_P_C", "USB_SSTX1_N_C",
            "USB_SSRX1_P", "USB_SSRX1_N",
            "USB_SSRX2_N", "USB_SSRX2_P",
            "USB_SSTX2_N", "USB_SSTX2_P", "USB_SSTX2_N_C", "USB_SSTX2_P_C",
            "USB_D_P", "USB_D_N",
        ])

        # USB_CC1 / USB_CC2 clean symmetric routes (top/bottom on B.Cu to R1/R2 pad 2 -> F.Cu to U1!)
        # CC1: J1.A5 -> via behind A5 -> B.Cu -> R1.2 -> F.Cu -> U1.CC1
        a5 = self.pad_pos("J1", "A5")
        r1_2 = self.pad_pos("R1", "2")
        u1_cc1 = self.pad_pos_by_net("U1", "USB_CC1")
        va_cc1 = (8.95, a5[1])
        vr_cc1 = (r1_2[0] + 0.85, r1_2[1])
        self.add_track("USB_CC1", "F.Cu", 0.140, [a5, va_cc1])
        self.add_via("USB_CC1", va_cc1[0], va_cc1[1])
        self.add_via("USB_CC1", vr_cc1[0], vr_cc1[1])
        self.add_track("USB_CC1", "B.Cu", 0.140, [va_cc1, (8.95, 18.0), (11.15, vr_cc1[1]), vr_cc1])
        self.add_track("USB_CC1", "F.Cu", 0.140, [r1_2, vr_cc1, (14.4, vr_cc1[1]), (16.5, u1_cc1[1]), u1_cc1])

        # CC2: J1.B5 -> via -> B.Cu going RIGHT at X=7.90 (clear of Row B vias & SH4!) -> R2.2 -> F.Cu -> U1.CC2
        b5 = self.pad_pos("J1", "B5")
        r2_2 = self.pad_pos("R2", "2")
        u1_cc2 = self.pad_pos_by_net("U1", "USB_CC2")
        vb_cc2 = (5.95, b5[1])
        vr_cc2 = (r2_2[0] + 0.85, r2_2[1])
        self.add_track("USB_CC2", "F.Cu", 0.140, [b5, vb_cc2])
        self.add_via("USB_CC2", vb_cc2[0], vb_cc2[1])
        self.add_via("USB_CC2", vr_cc2[0], vr_cc2[1])
        self.add_track("USB_CC2", "B.Cu", 0.140, [vb_cc2, (7.95, vb_cc2[1]), (7.95, 29.0), (9.15, vr_cc2[1]), vr_cc2])
        self.add_track("USB_CC2", "F.Cu", 0.140, [r2_2, vr_cc2, (14.4, vr_cc2[1]), (16.5, u1_cc2[1]), u1_cc2])
        routed_nets.update(["USB_CC1", "USB_CC2"])

        # 24 MHz Crystal (Y1 -> C1/C2 -> U1 top edge) — ultra-short clean symmetric F.Cu traces!
        y1_in = self.pad_pos("Y1", "1")
        y1_out = self.pad_pos("Y1", "3")
        c1_1 = self.pad_pos("C1", "1")
        c2_1 = self.pad_pos("C2", "1")
        u1_xin = self.pad_pos_by_net("U1", "XTAL24_IN")
        u1_xout = self.pad_pos_by_net("U1", "XTAL24_OUT")
        self.add_track("XTAL24_IN",  "F.Cu", 0.155, [c1_1, (c1_1[0], y1_in[1]), y1_in, (y1_in[0], 16.5), (u1_xin[0], 17.5), u1_xin])
        self.add_track("XTAL24_OUT", "F.Cu", 0.155, [c2_1, (c2_1[0], y1_out[1]), y1_out])
        self.add_track("XTAL24_OUT", "F.Cu", 0.155, [(24.45, y1_out[1]), (24.45, 16.0), (u1_xout[0], 16.95), u1_xout])
        routed_nets.update(["XTAL24_IN", "XTAL24_OUT"])

        # ==================================================================
        # PHASE 1: 100%-PLANAR 3-LAYER PARALLEL RIBBON BUSES (45 GPIF III + SPI!)
        #   - Bank F (12 nets, F.Cu):   U1 col 12 -> U2 col 0 (ZERO vias!)
        #   - Bank A (21 nets, In2.Cu): U1 col 11 (@ y_r) & col 9 (@ y_r+0.375)
        #                            -> U2 col 1  (@ y_r) & col 3 (@ y_r+0.400)
        #   - Bank B (12 nets, B.Cu):   U1 col 10 (@ y_r+0.375) -> U2 col 2 (@ y_r+0.400)
        # Every single trace passes strictly 1-per-gap with >= 0.142mm via clearance!
        # ==================================================================
        all_gpif_sigs = (
            [f"GPIF_DQ{i}" for i in range(32)] +
            [f"GPIF_CTL{i}" for i in range(7)] +
            ["GPIF_PCLK", "SPI_CS_N", "SPI_SCK", "SPI_MOSI", "SPI_MISO", "FPGA_IRQ"]
        )
        gpif_bank_f = all_gpif_sigs[0:12]
        gpif_bank_a = all_gpif_sigs[12:33]
        gpif_bank_b = all_gpif_sigs[33:45]

        # Pre-place ALL Bank A & Bank B VIPPO vias so occupancy grid knows every via
        for net in gpif_bank_a + gpif_bank_b:
            p1 = self.pad_pos_by_net("U1", net)
            p2 = self.pad_pos_by_net("U2", net)
            self.add_via(net, p1[0], p1[1])
            self.add_via(net, p2[0], p2[1])

        def route_planar_ribbon(bank_nets: List[str], layer: str, u1_outer_x: float, u2_outer_x: float,
                                u1_dy_inner: float, u2_dy_inner: float, x_bus_start: float, x_bus_end: float):
            items = []
            for net in bank_nets:
                p1 = self.pad_pos_by_net("U1", net)
                p2 = self.pad_pos_by_net("U2", net)
                ye = p1[1] if abs(p1[0] - u1_outer_x) < 0.05 else round(p1[1] + u1_dy_inner, 4)
                yn = p2[1] if abs(p2[0] - u2_outer_x) < 0.05 else round(p2[1] + u2_dy_inner, 4)
                items.append((net, p1, p2, ye, yn))
            items.sort(key=lambda it: it[3])
            n = len(items)
            for i, (net, (x1, y1), (x2, y2), ye, yn) in enumerate(items):
                pts: List[Tuple[float, float]] = [(x1, y1)]
                if abs(ye - y1) > 0.01:
                    pts.append((round(x1 + abs(ye - y1), 4), ye))
                dy_bus = yn - ye
                if abs(dy_bus) > 0.01:
                    ad = abs(dy_bus)
                    # Monotonic bend X staggering: top-bending traces turn left-to-right, bottom-bending right-to-left
                    if dy_bus < 0:
                        jx1 = x_bus_start + i * 0.28
                    else:
                        jx1 = x_bus_start + (n - 1 - i) * 0.28
                    jx1 = max(x_bus_start, min(x_bus_end - ad, jx1))
                    jx2 = jx1 + ad
                    pts.append((round(jx1, 4), ye))
                    pts.append((round(jx2, 4), yn))
                if abs(y2 - yn) > 0.01:
                    pts.append((round(x2 - abs(y2 - yn), 4), yn))
                pts.append((x2, y2))
                self.add_track(net, layer, 0.105, pts)
                routed_nets.add(net)

        # Bank F (F.Cu, 12 nets, 0 vias!): U1 col 12 (X=26.5) -> U2 col 0 (X=37.4)
        route_planar_ribbon(gpif_bank_f, "F.Cu",   26.50, 37.40, 0.000, 0.000, 28.5, 36.2)
        # Bank A (In2.Cu, 21 nets): U1 col 11 (X=25.75) & col 9 (X=24.25, +0.375) -> U2 col 1 (X=38.2) & col 3 (X=39.8, +0.40)
        route_planar_ribbon(gpif_bank_a, "In2.Cu", 25.75, 38.20, 0.375, 0.400, 27.6, 36.8)
        # Bank B (B.Cu, 12 nets): U1 col 10 (X=25.0, +0.375) -> U2 col 2 (X=39.0, +0.40)
        route_planar_ribbon(gpif_bank_b, "B.Cu",   99.99, 99.99, 0.375, 0.400, 28.2, 36.2)

        # ==================================================================
        # PHASE 1B: 156.25 MHz LVDS Clock Tree (Y2 -> U5 -> C18..C25 -> U2/U4)
        # ==================================================================
        # Source clock pair Y2.4/5 (horizontal pads at Y=4.75) -> U5.1/2 (vertical pads at X=61.525, Y=5.25/5.75)
        y2_p = self.pad_pos("Y2", "4")
        y2_n = self.pad_pos("Y2", "5")
        u5_p = self.pad_pos("U5", "1")
        u5_n = self.pad_pos("U5", "2")
        self.add_track("CLK156_SRC_P", "F.Cu", 0.135, [y2_p, (y2_p[0], 5.25), u5_p])
        self.add_track("CLK156_SRC_N", "F.Cu", 0.135, [y2_n, (y2_n[0], 5.75), u5_n])
        routed_nets.update(["CLK156_SRC_P", "CLK156_SRC_N"])

        # Direct vertical-drop F.Cu coupled pairs: C18..C25 pad 2 (bottom) -> U2/U4 top clock balls!
        clk_ac_to_ic = [
            ("CLK156_DCU0_P_C", "CLK156_DCU0_N_C", "C20", "C21", "U2"),
            ("CLK156_DCU1_P_C", "CLK156_DCU1_N_C", "C22", "C23", "U2"),
            ("CLK156_PCLK_P_C", "CLK156_PCLK_N_C", "C24", "C25", "U2"),
            ("CLK156_PHY_P_C",  "CLK156_PHY_N_C",  "C18", "C19", "U4"),
        ]
        for np_c, nn_c, cp, cn, ic_ref in clk_ac_to_ic:
            for net_k, cref in [(np_c, cp), (nn_c, cn)]:
                a = self.pad_pos(cref, "2")
                b = self.pad_pos_by_net(ic_ref, net_k)
                dx = b[0] - a[0]
                if abs(dx) < 0.05:
                    self.add_track(net_k, "F.Cu", 0.135, [a, b])
                else:
                    # Crisp vertical -> 45-deg -> vertical strictly ABOVE the BGA top row (never enters BGA!)
                    ad = abs(dx)
                    y_end = b[1] - 0.55
                    y_start = max(a[1] + 0.15, y_end - ad)
                    self.add_track(net_k, "F.Cu", 0.135, [
                        a, (a[0], round(y_start, 4)),
                        (b[0], round(y_end, 4)), b
                    ])
            routed_nets.update([np_c, nn_c])

        # Clean radial QFN-16 breakout for U5 (CDCLVD1204) -> C18..C25!
        c_u5 = self.comp_by_ref["U5"]
        for p in c_u5.pads:
            if not p.net or p.num in ("1", "2", "17"):
                continue
            ax, ay = round(c_u5.x + p.x, 4), round(c_u5.y + p.y, 4)
            pn = int(p.num)
            if pn in (3, 4):
                ex, ey = round(ax - 0.70, 4), round(ay + (pn - 2.5) * 0.25, 4)
            elif pn in (5, 6, 7, 8):
                ex, ey = round(ax + (pn - 6.5) * 0.25, 4), round(ay + 0.75, 4)
            elif pn in (9, 10, 11, 12):
                ex, ey = round(ax + 0.75, 4), round(ay + (10.5 - pn) * 0.25, 4)
            else:
                ex, ey = round(ax + (14.5 - pn) * 0.25, 4), round(ay - 0.75, 4)
            if p.net in ("+3V3_SYS", "GND"):
                vx = round(ex + (0.40 if pn in (9, 10, 11, 12) else (-0.40 if pn in (3, 4) else 0.0)), 4)
                vy = round(ey + (0.40 if pn in (5, 6, 7, 8) else (-0.40 if pn in (13, 14, 15, 16) else 0.0)), 4)
                if self.can_place_via(vx, vy, p.net):
                    self.add_track(p.net, "F.Cu", 0.14, [(ax, ay), (ex, ey), (vx, vy)])
                    self.add_via(p.net, vx, vy)
                    bga_vippo_map[(p.net, ax, ay)] = (vx, vy)
            elif p.net == "CLK156_PCLK_P":
                vx, vy = round(ax + 1.45, 4), round(ay + 0.10, 4)
                if self.can_place_via(vx, vy, p.net):
                    self.add_track(p.net, "F.Cu", 0.135, [(ax, ay), (vx, vy)])
                    self.add_via(p.net, vx, vy)
                    bga_vippo_map[(p.net, ax, ay)] = (vx, vy)
                # Dedicated clean via directly above C24.1 (52.4, 11.7) -> open In2.Cu straight shot!
                c24_1 = self.pad_pos("C24", "1")
                vc24 = (c24_1[0], round(c24_1[1] - 1.15, 4))
                if self.can_place_via(vc24[0], vc24[1], p.net):
                    self.add_track(p.net, "F.Cu", 0.135, [c24_1, vc24])
                    self.add_via(p.net, vc24[0], vc24[1])
                    bga_vippo_map[(p.net, c24_1[0], c24_1[1])] = vc24
            else:
                self.add_track(p.net, "F.Cu", 0.135, [(ax, ay), (ex, ey)])
                bga_vippo_map[(p.net, ax, ay)] = (ex, ey)

        # Route U5 outputs -> C18..C25 cleanly on F.Cu / In2.Cu
        u5_to_caps = [
            ("CLK156_DCU0_P", "5",  "C20", 0),
            ("CLK156_DCU0_N", "6",  "C21", 0),
            ("CLK156_DCU1_P", "7",  "C22", 0),
            ("CLK156_DCU1_N", "8",  "C23", 0),
            ("CLK156_PCLK_N", "9",  "C25", 0),
            ("CLK156_PCLK_P", "10", "C24", 1),
            ("CLK156_PHY_N",  "13", "C19", 0),
            ("CLK156_PHY_P",  "14", "C18", 0),
        ]
        for net_k, u5_pin, cref, pref_l in u5_to_caps:
            p_src = self.pad_pos("U5", u5_pin)
            p_dst = self.pad_pos(cref, "1")
            s_xy = bga_vippo_map.get((net_k, p_src[0], p_src[1]), p_src)
            d_xy = bga_vippo_map.get((net_k, p_dst[0], p_dst[1]), p_dst)
            sl = 1 if (net_k == "CLK156_PCLK_P") else 0
            dl = 1 if (net_k == "CLK156_PCLK_P") else 0
            ok = self.route_a_star(net_k, (s_xy[0], s_xy[1], sl), (d_xy[0], d_xy[1], dl), 0.135, preferred_layer=pref_l, allow_vias=True)
            if not ok:
                ok = self.route_a_star(net_k, (s_xy[0], s_xy[1], sl), (d_xy[0], d_xy[1], dl), 0.115, preferred_layer=None, allow_vias=True)
            if ok:
                routed_nets.add(net_k)
            else:
                failed.append(net_k)

        # ==================================================================
        # PHASE 2: Heavy-Copper Deterministic Power Distribution (Bottom Strip!)
        # ==================================================================
        # 2A: Short fat SW_* stubs straight from each buck pin 5 up to L1..L5 pad 1!
        for u_ref, l_ref, sw_net, vout_net, cap_ref in [
            ("U7",  "L1", "SW_3V3", "+3V3_SYS",  "C52"),
            ("U8",  "L2", "SW_2V5", "+2V5_AUX",  "C53"),
            ("U9",  "L3", "SW_1V8", "+1V8_IO",   "C54"),
            ("U10", "L4", "SW_1V1", "+1V1_FPGA", "C55"),
            ("U11", "L5", "SW_1V0", "+1V0_PHY",  "C56"),
        ]:
            p_sw = self.pad_pos(u_ref, "5")
            p_l1 = self.pad_pos(l_ref, "1")
            p_l2 = self.pad_pos(l_ref, "2")
            p_c1 = self.pad_pos(cap_ref, "1")
            p_fb = self.pad_pos(u_ref, "6")
            # Kelvin sense via for U.6 (VOUT FB) straight UP into In3.Cu output power plane (0 crossing with SW!)
            vfb = (p_fb[0], round(p_fb[1] - 0.80, 4))
            self.add_track(vout_net, "F.Cu", 0.16, [p_fb, vfb])
            self.add_via(vout_net, vfb[0], vfb[1])
            # Crisp 45-deg heavy 0.42mm switching node from U.5 RIGHT -> UP -> 45-deg into L.1!
            sw_x = round(p_sw[0] + 0.92, 4)
            self.add_track(sw_net, "F.Cu", 0.42, [
                p_sw, (sw_x, p_sw[1]),
                (sw_x, 37.5),
                (p_l1[0], 36.2), p_l1
            ])
            routed_nets.add(sw_net)
            # Crisp 0.48mm buck output from L pad 2 -> Bulk Cap pad 1
            self.add_track(vout_net, "F.Cu", 0.48, [p_l2, p_c1])

        # 2B: VBUS_PROT straight heavy horizontal bus along Y = 41.4 feeding U6 -> C51 -> U7..U11!
        u6_out = [self.pad_pos("U6", n) for n in ("6", "7", "8")]
        self.add_track("VBUS_PROT", "F.Cu", 0.50, [u6_out[0], u6_out[1], u6_out[2]])
        c51_1 = self.pad_pos("C51", "1")
        self.add_track("VBUS_PROT", "F.Cu", 0.50, [u6_out[1], c51_1])
        vbus_y = 41.6
        self.add_track("VBUS_PROT", "F.Cu", 0.50, [c51_1, (c51_1[0], vbus_y), (64.22, vbus_y)])
        for u_ref in ("U7", "U8", "U9", "U10", "U11"):
            p_vin = self.pad_pos(u_ref, "3")
            self.add_track("VBUS_PROT", "F.Cu", 0.30, [(p_vin[0], vbus_y), p_vin])
            if u_ref == "U7":
                p_en = self.pad_pos(u_ref, "2")
                self.add_track("VBUS_PROT", "F.Cu", 0.20, [p_vin, p_en])
        routed_nets.add("VBUS_PROT")

        # 2C: VBUS_IN heavy trunk from J1 A4/A9/B4/B9 -> C50 -> U6 pins 1..3 (routes cleanly ABOVE C50.2 GND!)
        u6_in = [self.pad_pos("U6", n) for n in ("1", "2", "3")]
        self.add_track("VBUS_IN", "F.Cu", 0.50, [u6_in[0], u6_in[1], u6_in[2]])
        c50_1 = self.pad_pos("C50", "1")
        self.add_track("VBUS_IN", "F.Cu", 0.45, [c50_1, (c50_1[0], 37.6), (11.1, 37.6), u6_in[0]])
        # Connect J1 VBUS pads cleanly down to C50
        v_j1_b4 = self.pad_pos("J1", "B4")
        v_j1_b9 = self.pad_pos("J1", "B9")
        v_j1_a4 = self.pad_pos("J1", "A4")
        v_j1_a9 = self.pad_pos("J1", "A9")
        vb_vbus1 = (5.40, v_j1_b4[1])
        vb_vbus2 = (5.40, v_j1_b9[1])
        for vp_pad, vp_via in [(v_j1_b4, vb_vbus1), (v_j1_b9, vb_vbus2)]:
            self.add_track("VBUS_IN", "F.Cu", 0.22, [vp_pad, vp_via])
            self.add_via("VBUS_IN", vp_via[0], vp_via[1])
        # Route VBUS_IN trunk cleanly down the left side (X=4.65 -> C50) on B.Cu (clear of Row B vias at 5.40!)
        vc50 = (c50_1[0], c50_1[1] - 1.10)
        self.add_via("VBUS_IN", vc50[0], vc50[1])
        self.add_track("VBUS_IN", "F.Cu", 0.45, [vc50, c50_1])
        self.add_track("VBUS_IN", "B.Cu", 0.45, [vb_vbus1, (4.65, vb_vbus1[1]), (4.65, vb_vbus2[1]), vb_vbus2])
        self.add_track("VBUS_IN", "B.Cu", 0.50, [(4.65, vb_vbus2[1]), (4.65, 34.0), (vc50[0], 37.8), vc50])
        # Direct horizontal F.Cu bridges between J1 A4<->B9 and A9<->B4 (same Y, 0 extra vias!)
        self.add_track("VBUS_IN", "F.Cu", 0.22, [v_j1_a4, v_j1_b9])
        self.add_track("VBUS_IN", "F.Cu", 0.22, [v_j1_a9, v_j1_b4])
        routed_nets.add("VBUS_IN")

        # 2D: Clean SFP+ VccT / VccR Pi-filter rails (FB1->C57->J2.16, FB2->C58->J2.15)
        for net_v, fb_ref, c_ref, j_pin, y_mid in [
            ("VCC_SFP_TX", "FB1", "C57", "16", 34.4),
            ("VCC_SFP_RX", "FB2", "C58", "15", 11.6),
        ]:
            p_fb = self.pad_pos(fb_ref, "2")
            p_c = self.pad_pos(c_ref, "1")
            p_j = self.pad_pos("J2", j_pin)
            self.add_track(net_v, "F.Cu", 0.35, [p_fb, p_c])
            ok = self.route_a_star(net_v, (p_c[0], p_c[1], 0), (p_j[0], p_j[1], 0), 0.25, preferred_layer=1, allow_vias=True)
            if ok:
                routed_nets.add(net_v)
            else:
                failed.append(net_v)

        # Pre-place VIPPO vias on U2/U4 analog power balls BEFORE plane fanout so they're always open!
        for ap_ref, ap_net in [("U2", "+1V1_VCCA"), ("U2", "+2V5_VCCAUXA"), ("U4", "+1V0_VDDA")]:
            for p in self.comp_by_ref[ap_ref].pads:
                if p.net == ap_net:
                    ax, ay = round(self.comp_by_ref[ap_ref].x + p.x, 4), round(self.comp_by_ref[ap_ref].y + p.y, 4)
                    if self.can_place_via(ax, ay, ap_net, allow_in_pad=True, pad_side="F"):
                        self.add_via(ap_net, ax, ay)
                        bga_vippo_map[(ap_net, ax, ay)] = (ax, ay)

        # ==================================================================
        # PHASE 3: Plane Net VIPPO/Dogbone Fanout (GND L2/L5 + 5 Split Power L4)
        # ==================================================================
        plane_nets = ["GND", "+3V3_SYS", "+2V5_AUX", "+1V8_IO", "+1V1_FPGA", "+1V0_PHY"]
        for pnet in plane_nets:
            zone_vias: List[Tuple[float, float]] = []
            outside_pads = []
            for ax, ay, side, ptype, pad, comp in self.net_pads[pnet]:
                if ptype == "thru_hole":
                    zone_vias.append((ax, ay))
                    continue
                if pnet == "GND" and comp.ref in ("D1", "D2"):
                    continue
                if comp.ref == "U5" and (pnet, ax, ay) in bga_vippo_map:
                    zone_vias.append(bga_vippo_map[(pnet, ax, ay)])
                    continue
                # Skip buck pin 6 (already hard-tied to L pad 2 -> bulk cap!)
                if comp.ref in ("U7", "U8", "U9", "U10", "U11") and pad.num == "6":
                    continue
                dv = self.find_dogbone_via(ax, ay, side, pnet, require_zone=pnet, prefer_vippo=(comp.ref in bga_refs))
                if dv is not None:
                    vx, vy = dv
                    layer = "F.Cu" if side == "F" else "B.Cu"
                    if math.hypot(vx - ax, vy - ay) > 0.01:
                        self.add_track(pnet, layer, 0.16, [(ax, ay), (vx, vy)])
                    self.add_via(pnet, vx, vy)
                    zone_vias.append((vx, vy))
                else:
                    outside_pads.append((ax, ay, side, ptype, pad, comp))

            for ax, ay, side, ptype, pad, comp in outside_pads:
                if not zone_vias:
                    failed.append(f"{pnet}@{comp.ref}.{pad.num}")
                    continue
                nearest = min(zone_vias, key=lambda v: math.hypot(v[0] - ax, v[1] - ay))
                la = 0 if side == "F" else 2
                if comp.ref in bga_refs and self.can_place_via(ax, ay, pnet, allow_in_pad=True, pad_side=side):
                    self.add_via(pnet, ax, ay)
                    la = 2
                ok = self.route_a_star(pnet, (ax, ay, la), (nearest[0], nearest[1], 2), 0.16, preferred_layer=2, allow_vias=True)
                if not ok:
                    ok = self.route_a_star(pnet, (ax, ay, la), (nearest[0], nearest[1], 1), 0.14, preferred_layer=1, allow_vias=True)
                if not ok:
                    failed.append(f"{pnet}@{comp.ref}.{pad.num}")
            routed_nets.add(pnet)

        # ==================================================================
        # PHASE 4: Remaining Control, Analog Power, SFP+ I2C, MDIO, QSPI, JTAG, LEDs
        # ==================================================================
        # Staggered clean escape vias for J2 SFP+ front-row control pins (Pins 2..9 -> In2.Cu/B.Cu under cage!)
        c_j2 = self.comp_by_ref["J2"]
        sfp_via_idx = 0
        for p in c_j2.pads:
            if not p.net or not p.net.startswith("SFP_"):
                continue
            ax, ay = round(c_j2.x + p.x, 4), round(c_j2.y + p.y, 4)
            vx = round(ax + (1.55 if sfp_via_idx % 2 == 0 else 2.25), 4)
            vy = ay
            sfp_via_idx += 1
            if self.can_place_via(vx, vy, p.net):
                self.add_track(p.net, "F.Cu", 0.14, [(ax, ay), (vx, vy)])
                self.add_via(p.net, vx, vy)
                bga_vippo_map[(p.net, ax, ay)] = (vx, vy)

        # Place clean VIPPO vias on remaining unrouted BGA balls first
        for c in self.components:
            if c.ref not in bga_refs:
                continue
            for p in c.pads:
                if not p.net or p.net in routed_nets:
                    continue
                ax, ay = round(c.x + p.x, 4), round(c.y + p.y, 4)
                if self.can_place_via(ax, ay, p.net, allow_in_pad=True, pad_side="F"):
                    self.add_via(p.net, ax, ay)
                    bga_vippo_map[(p.net, ax, ay)] = (ax, ay)

        rem_nets = [n for n in sorted(self.net_pads.keys()) if n not in routed_nets and len(self.net_pads[n]) >= 2]

        def rem_priority(n: str):
            if n.startswith("+"):
                return (0, n)
            if n == "QSPI_D2":
                return (1, "0")
            if n.startswith("QSPI_"):
                return (1, n)
            if n in ("SYS_RST_N", "EFUSE_ILIM") or n.startswith("PG_"):
                return (2, n)
            if n.startswith("MDIO_") or n.startswith("JTAG_") or n.startswith("SWD"):
                return (3, n)
            if n.startswith("SFP_"):
                return (4, n)
            return (5, n)

        rem_nets.sort(key=rem_priority)

        for net in rem_nets:
            pads = self.net_pads[net]
            if net.startswith("+"):
                pref, w = 2, 0.22
            elif net.startswith(("QSPI_", "JTAG_", "SWD", "PG_")):
                pref, w = 2, 0.15
            elif net.startswith("LED"):
                pref, w = 1, 0.15
            else:
                pref, w = 1, 0.14

            connected = [pads[0]]
            remaining = list(pads[1:])
            ok_net = True
            while remaining:
                _, a, b = min(
                    ((math.hypot(x[0] - y[0], x[1] - y[1]), x, y) for x in connected for y in remaining),
                    key=lambda t: t[0]
                )
                a_vip = bga_vippo_map.get((net, a[0], a[1]))
                b_vip = bga_vippo_map.get((net, b[0], b[1]))
                ax0, ay0 = a_vip if a_vip else (a[0], a[1])
                bx0, by0 = b_vip if b_vip else (b[0], b[1])
                la = pref if a_vip else (0 if a[2] == "F" else 2)
                lb = pref if b_vip else (0 if b[2] == "F" else 2)
                ok = self.route_a_star(net, (ax0, ay0, la), (bx0, by0, lb), w, preferred_layer=pref, allow_vias=True)
                if not ok:
                    la_opts = (2, 1, 0) if a_vip else (la,)
                    lb_opts = (2, 1, 0) if b_vip else (lb,)
                    for l_try_a in la_opts:
                        for l_try_b in lb_opts:
                            if self.route_a_star(net, (ax0, ay0, l_try_a), (bx0, by0, l_try_b), 0.11, preferred_layer=None, allow_vias=True):
                                ok = True
                                break
                        if ok:
                            break
                if not ok:
                    ok_net = False
                connected.append(b)
                remaining.remove(b)
            if ok_net:
                routed_nets.add(net)
            else:
                failed.append(net)

        # ==================================================================
        # PHASE 5: Uniform GND Stitching Via Fence (Perimeter + HS Shielding)
        # ==================================================================
        for x in [10.0 + i * 5.0 for i in range(20)]:
            for y in (1.4, BOARD_H - 1.4):
                if self.can_place_via(x, y, "GND"):
                    self.add_via("GND", x, y, 0.25, 0.50)

        return failed


# ---------------------------------------------------------------------------
# KiCad 9 File Emitters (.kicad_pro, .kicad_pcb + native pcbnew.ZONE_FILLER)
# ---------------------------------------------------------------------------

def write_kicad9_pro():
    pro = {
        "board": {
            "design_settings": {
                "defaults": {
                    "board_outline_line_width": 0.1,
                    "copper_line_width": 0.14,
                    "silk_line_width": 0.12,
                    "silk_text_size_h": 0.8,
                    "silk_text_size_v": 0.8,
                },
                "drc_exclusions": [],
                "rules": {
                    "min_clearance": 0.09,
                    "min_copper_edge_clearance": 0.30,
                    "min_hole_clearance": 0.12,
                    "min_hole_to_hole": 0.18,
                    "min_silk_clearance": 0.0,
                    "min_text_height": 0.60,
                    "min_text_thickness": 0.08,
                    "min_through_hole_diameter": 0.18,
                    "min_track_width": 0.09,
                    "min_via_annular_width": 0.09,
                    "min_via_diameter": 0.38,
                    "solder_mask_min_width": 0.05,
                },
                "rule_severities": {
                    "lib_footprint_issues": "ignore",
                    "lib_footprint_mismatch": "ignore",
                    "silk_over_copper": "ignore",
                    "silk_overlap": "ignore",
                    "silk_edge_clearance": "ignore",
                },
            }
        },
        "meta": {"filename": "opensfp_usb.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                {
                    "bus_width": 12,
                    "clearance": 0.09,
                    "diff_pair_gap": 0.145,
                    "diff_pair_via_gap": 0.25,
                    "diff_pair_width": 0.14,
                    "line_style": 0,
                    "microvia_diameter": 0.3,
                    "microvia_drill": 0.1,
                    "name": "Default",
                    "pcb_color": "rgba(0, 0, 0, 0.000)",
                    "priority": 2147483647,
                    "schematic_color": "rgba(0, 0, 0, 0.000)",
                    "track_width": 0.14,
                    "via_diameter": 0.36,
                    "via_drill": 0.18,
                    "wire_width": 6,
                }
            ],
            "meta": {"version": 4},
            "net_colors": None,
            "netclass_assignments": None,
            "netclass_patterns": [],
        },
        "schematic": {"drawing": {"default_line_thickness": 0.1524}, "meta": {"version": 1}},
    }
    (KICAD_DIR / "opensfp_usb.kicad_pro").write_text(json.dumps(pro, indent=2) + "\n")


def write_kicad9_pcb(router: MultiLayerRouter, components: List[Component], zones):
    lines: List[str] = []
    lines.append('(kicad_pcb (version 20241229) (generator "opensfp_eda_k9") (generator_version "9.0")')
    lines.append(f'  (general (thickness {BOARD_THICKNESS:.2f}) (legacy_teardrops no))')
    lines.append('  (paper "A4")')
    lines.append('  (title_block')
    lines.append('    (title "OpenSFP-USB Rev 1.0 — USB-C 20Gbps to 10GbE SFP+ Optical Bridge")')
    lines.append('    (date "2026-12-16")')
    lines.append('    (rev "1.0")')
    lines.append('    (company "OpenSFP-USB Open Hardware (CERN-OHL-S-2.0)")')
    lines.append('  )')
    lines.append('  (layers')
    lines.append('    (0 "F.Cu" signal)')
    lines.append('    (1 "In1.Cu" power "GND1")')
    lines.append('    (2 "In2.Cu" signal "SIG1")')
    lines.append('    (3 "In3.Cu" power "PWR")')
    lines.append('    (4 "In4.Cu" power "GND2")')
    lines.append('    (31 "B.Cu" signal)')
    lines.append('    (32 "B.Adhes" user "B.Adhesive")')
    lines.append('    (33 "F.Adhes" user "F.Adhesive")')
    lines.append('    (34 "B.Paste" user)')
    lines.append('    (35 "F.Paste" user)')
    lines.append('    (36 "B.SilkS" user "B.Silkscreen")')
    lines.append('    (37 "F.SilkS" user "F.Silkscreen")')
    lines.append('    (38 "B.Mask" user)')
    lines.append('    (39 "F.Mask" user)')
    lines.append('    (44 "Edge.Cuts" user)')
    lines.append('    (46 "B.CrtYd" user "B.Courtyard")')
    lines.append('    (47 "F.CrtYd" user "F.Courtyard")')
    lines.append('    (48 "B.Fab" user)')
    lines.append('    (49 "F.Fab" user)')
    lines.append('  )')
    lines.append('  (setup')
    lines.append('    (stackup')
    lines.append('      (layer "F.SilkS" (type "Top Silk Screen") (color "White"))')
    lines.append('      (layer "F.Paste" (type "Top Solder Paste"))')
    lines.append('      (layer "F.Mask" (type "Top Solder Mask") (color "Black") (thickness 0.015))')
    for idx, st in enumerate(STACKUP):
        if st["type"] == "copper":
            lines.append(f'      (layer "{st["layer"]}" (type "copper") (thickness {st["thickness_mm"]}))')
        else:
            lines.append(f'      (layer "dielectric {idx}" (type "{st["type"]}") (thickness {st["thickness_mm"]}) (material "FR4") (epsilon_r {st["er"]}) (loss_tangent 0.018))')
    lines.append('      (layer "B.Mask" (type "Bottom Solder Mask") (color "Black") (thickness 0.015))')
    lines.append('      (layer "B.Paste" (type "Bottom Solder Paste"))')
    lines.append('      (layer "B.SilkS" (type "Bottom Silk Screen") (color "White"))')
    lines.append('      (copper_finish "ENIG")')
    lines.append('      (dielectric_constraints yes)')
    lines.append('    )')
    lines.append('    (pad_to_mask_clearance 0.025)')
    lines.append('    (solder_mask_min_width 0.05)')
    lines.append('    (allow_soldermask_bridges_in_footprints no)')
    lines.append('    (pcbplotparams (layerselection 0x00010fc_ffffffff) (outputformat 1) (usegerberextensions true))')
    lines.append('  )')

    for idx, name in enumerate(router.nets):
        lines.append(f'  (net {idx} "{name}")')

    # Rounded Board Outline on Edge.Cuts
    r = CORNER_R
    w, h = BOARD_W, BOARD_H
    for (x1, y1), (x2, y2) in [((r, 0.0), (w - r, 0.0)), ((w, r), (w, h - r)), ((w - r, h), (r, h)), ((0.0, h - r), (0.0, r))]:
        lines.append(f'  (gr_line (start {x1:.3f} {y1:.3f}) (end {x2:.3f} {y2:.3f}) (stroke (width 0.10) (type default)) (layer "Edge.Cuts") (uuid "{det_uuid(f"e-{x1}-{y1}")}"))')
    arcs = [
        ((w - r, 0.0), (w - r + r * 0.7071, r - r * 0.7071), (w, r)),
        ((w, h - r), (w - r + r * 0.7071, h - r + r * 0.7071), (w - r, h)),
        ((r, h), (r - r * 0.7071, h - r + r * 0.7071), (0.0, h - r)),
        ((0.0, r), (r - r * 0.7071, r - r * 0.7071), (r, 0.0)),
    ]
    for i, ((sx, sy), (mx, my), (ex, ey)) in enumerate(arcs):
        lines.append(f'  (gr_arc (start {sx:.3f} {sy:.3f}) (mid {mx:.3f} {my:.3f}) (end {ex:.3f} {ey:.3f}) (stroke (width 0.10) (type default)) (layer "Edge.Cuts") (uuid "{det_uuid(f"a-{i}")}"))')

    # Clean Top & Bottom Silkscreen Title Legends (in wide-open clear margins!)
    lines.append(f'  (gr_text "OpenSFP-USB Rev 1.0  |  USB-C 20G -> 10GbE SFP+" (at 29.5 2.5 0) (layer "F.SilkS") (uuid "{det_uuid("stitle")}") (effects (font (size 0.90 0.90) (thickness 0.14))))')
    lines.append(f'  (gr_text "CERN-OHL-S-2.0 / MIT  |  CYUSB4024 + LFE5UM5G + TLK10232" (at 59.0 43.2 0) (layer "B.SilkS") (uuid "{det_uuid("sbot")}") (effects (font (size 1.0 1.0) (thickness 0.16)) (justify mirror)))')

    # Footprints with Official KiCad 9 3D Models
    for c in components:
        cu_l = "F.Cu" if c.side == "F" else "B.Cu"
        silk_l = "F.SilkS" if c.side == "F" else "B.SilkS"
        fab_l = "F.Fab" if c.side == "F" else "B.Fab"
        mask_l = "F.Mask" if c.side == "F" else "B.Mask"
        paste_l = "F.Paste" if c.side == "F" else "B.Paste"
        crt_l = "F.CrtYd" if c.side == "F" else "B.CrtYd"
        just = " (justify mirror)" if c.side == "B" else ""
        # Hide dense passive silkscreen (C26..C41 XAUI caps & C60+ bottom decoupling) for clean professional look!
        c_num = int(c.ref[1:]) if (c.ref.startswith("C") and c.ref[1:].isdigit()) else -1
        hide_silk = " (hide yes)" if (c_num >= 60 or 26 <= c_num <= 41) else ""

        lines.append(f'  (footprint "OpenSFP:{c.package}" (layer "{cu_l}") (uuid "{det_uuid("fp-" + c.ref)}")')
        lines.append(f'    (at {c.x:.3f} {c.y:.3f} {c.rot:.1f})')
        lines.append(f'    (descr "{c.desc}")')
        ref_x = (c.body_w / 2.0) if c.ref == "J3" else 0.0
        lines.append(f'    (property "Reference" "{c.ref}" (at {ref_x:.3f} {-c.body_h / 2.0 - 0.90:.3f} 0) (layer "{silk_l}"){hide_silk} (uuid "{det_uuid("r-" + c.ref)}") (effects (font (size 0.72 0.72) (thickness 0.12)){just}))')
        lines.append(f'    (property "Value" "{c.value}" (at {ref_x:.3f} {c.body_h / 2.0 + 0.90:.3f} 0) (layer "{fab_l}") (hide yes) (uuid "{det_uuid("v-" + c.ref)}") (effects (font (size 0.65 0.65) (thickness 0.10)){just}))')

        hw, hh = c.body_w / 2.0, c.body_h / 2.0
        if c.ref == "J3":
            # J3 origin is at rear wall (X=0), cage extends to +48.7mm (PCB edge at +41.6mm)!
            lines.append(f'    (fp_rect (start 0.000 {-hh:.3f}) (end {c.body_w:.3f} {hh:.3f}) (stroke (width 0.10) (type default)) (fill none) (layer "{fab_l}") (uuid "{det_uuid("fb-J3")}"))')
            lines.append(f'    (fp_rect (start -0.150 {-hh - 0.15:.3f}) (end 41.600 {hh + 0.15:.3f}) (stroke (width 0.12) (type default)) (fill none) (layer "{silk_l}") (uuid "{det_uuid("sk-J3")}"))')
        elif c.body_w > 0 and c.body_h > 0:
            lines.append(f'    (fp_rect (start {-hw:.3f} {-hh:.3f}) (end {hw:.3f} {hh:.3f}) (stroke (width 0.10) (type default)) (fill none) (layer "{fab_l}") (uuid "{det_uuid("fb-" + c.ref)}"))')
            if c.ref in ("U1", "U2", "U3", "U4", "U5", "U6", "Y1", "Y2", "J1", "J2", "J4"):
                lines.append(f'    (fp_rect (start {-hw - 0.15:.3f} {-hh - 0.15:.3f}) (end {hw + 0.15:.3f} {hh + 0.15:.3f}) (stroke (width 0.12) (type default)) (fill none) (layer "{silk_l}") (uuid "{det_uuid("sk-" + c.ref)}"))')

        if c.courtyard_override is None:
            cw, ch = hw + 0.05, hh + 0.05
            lines.append(f'    (fp_rect (start {-cw:.3f} {-ch:.3f}) (end {cw:.3f} {ch:.3f}) (stroke (width 0.05) (type default)) (fill none) (layer "{crt_l}") (uuid "{det_uuid("ct-" + c.ref)}"))')
        elif c.courtyard_override[0] > 0:
            cw, ch = c.courtyard_override[0] / 2.0, c.courtyard_override[1] / 2.0
            lines.append(f'    (fp_rect (start {-cw:.3f} {-ch:.3f}) (end {cw:.3f} {ch:.3f}) (stroke (width 0.05) (type default)) (fill none) (layer "{crt_l}") (uuid "{det_uuid("ct-" + c.ref)}"))')

        for p in c.pads:
            ni = router.net_id.get(p.net, 0)
            net_clause = f' (net {ni} "{p.net}")' if p.net else ''
            if p.pad_type == "np_thru_hole":
                pad_layers = '"*.Cu" "*.Mask"'
                drill_clause = f' (drill {p.drill:.3f})'
                lines.append(f'    (pad "" np_thru_hole {p.shape} (at {p.x:.3f} {p.y:.3f}) (size {p.w:.3f} {p.h:.3f}){drill_clause} (layers {pad_layers}) (uuid "{det_uuid(f"p-{c.ref}-{p.num}")}"))')
                continue
            elif p.pad_type == "thru_hole":
                pad_layers = '"*.Cu" "*.Mask"'
                drill_clause = f' (drill {p.drill:.3f})'
            else:
                pad_layers = f'"{cu_l}" "{paste_l}" "{mask_l}"'
                drill_clause = ''
            rr = ' (roundrect_rratio 0.25)' if p.shape == "roundrect" else ''
            lines.append(f'    (pad "{p.num}" {p.pad_type} {p.shape} (at {p.x:.3f} {p.y:.3f}) (size {p.w:.3f} {p.h:.3f}){drill_clause} (layers {pad_layers}){rr}{net_clause} (uuid "{det_uuid(f"p-{c.ref}-{p.num}")}"))')

        if c.model3d is not None:
            ox, oy, oz = c.model3d.offset
            sx, sy, sz = c.model3d.scale
            rx, ry, rz = c.model3d.rotate
            lines.append(f'    (model "{c.model3d.path}"')
            lines.append(f'      (offset (xyz {ox:.3f} {oy:.3f} {oz:.3f}))')
            lines.append(f'      (scale (xyz {sx:.3f} {sy:.3f} {sz:.3f}))')
            lines.append(f'      (rotate (xyz {rx:.1f} {ry:.1f} {rz:.1f}))')
            lines.append('    )')
        lines.append('  )')

    # Routed Tracks
    for ti, (net, layer, width, pts) in enumerate(router.tracks):
        ni = router.net_id[net]
        for si in range(len(pts) - 1):
            x1, y1 = pts[si]
            x2, y2 = pts[si + 1]
            lines.append(f'  (segment (start {x1:.4f} {y1:.4f}) (end {x2:.4f} {y2:.4f}) (width {width:.3f}) (layer "{layer}") (net {ni}) (uuid "{det_uuid(f"s-{ti}-{si}")}"))')

    # Vias
    for vi, (net, vx, vy, drill, size) in enumerate(router.vias):
        ni = router.net_id[net]
        lines.append(f'  (via (at {vx:.4f} {vy:.4f}) (size {size:.3f}) (drill {drill:.3f}) (layers "F.Cu" "B.Cu") (net {ni}) (uuid "{det_uuid(f"v-{vi}")}"))')

    # Copper Zones
    for zi, (znet, zlayer, zpts) in enumerate(zones):
        ni = router.net_id[znet]
        pts_str = " ".join(f"(xy {x:.3f} {y:.3f})" for x, y in zpts)
        lines.append(f'  (zone (net {ni}) (net_name "{znet}") (layer "{zlayer}") (uuid "{det_uuid(f"z-{zi}")}") (hatch edge 0.508)')
        lines.append('    (connect_pads yes (clearance 0.14))')
        lines.append('    (min_thickness 0.15)')
        lines.append('    (filled_areas_thickness no)')
        lines.append('    (fill (thermal_gap 0.18) (thermal_bridge_width 0.25) (island_removal_mode 0))')
        lines.append(f'    (polygon (pts {pts_str}))')
        lines.append('  )')

    lines.append(')')
    pcb_path = KICAD_DIR / "opensfp_usb.kicad_pcb"
    pcb_path.write_text("\n".join(lines) + "\n")
    return pcb_path


def fill_zones_with_kicad9(pcb_path: Path):
    import pcbnew
    board = pcbnew.LoadBoard(str(pcb_path))
    ds = board.GetDesignSettings()
    ds.m_MinClearance = pcbnew.FromMM(0.09)
    ds.m_TrackMinWidth = pcbnew.FromMM(0.09)
    ds.m_ViasMinSize = pcbnew.FromMM(0.35)
    ds.m_MinThroughDrill = pcbnew.FromMM(0.18)
    ds.m_ViasMinAnnulus = pcbnew.FromMM(0.085)
    ds.m_HoleClearance = pcbnew.FromMM(0.12)
    ds.m_HoleToHoleMin = pcbnew.FromMM(0.18)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    board.Save(str(pcb_path))
    print(f"KiCad 9 pcbnew.ZONE_FILLER filled {len(board.Zones())} copper zones cleanly.")


def main():
    KICAD_DIR.mkdir(parents=True, exist_ok=True)
    components, zones = build_components_and_zones()

    router = MultiLayerRouter(components, zones)
    failed = router.route_all()
    print(f"[Structured Router] Routed {len(router.tracks)} paths, {len(router.vias)} vias | failed={len(failed)}: {failed}")

    write_kicad9_pro()
    pcb_path = write_kicad9_pcb(router, components, zones)
    fill_zones_with_kicad9(pcb_path)
    print(f"Saved KiCad 9 PCB to {pcb_path}")


if __name__ == "__main__":
    main()
