#!/usr/bin/env python3
"""Silkscreen generator (MIT): places the content of pcb/silk.yaml on the finished board.

Runs as the last build stage (pcb/build_pcb.py), after routing and pours; touches only silk / fab text and
graphics, never copper, placement or nets. Standalone: `silk.py IN.kicad_pcb OUT.kicad_pcb` (IN built with
`build_pcb.py --no-silk`).

Model: one 0.05 mm occupancy raster per side. Hard obstacles = mask openings (+ pad clearance), holes, part
bodies on the top (text under a part is invisible), the SFP cage, the board edge band and every silk item already
placed (+ silk spacing). Tented vias only add cost. Each item is searched over candidate positions (around its
part, or around a hint) and the cheapest legal one wins; a part label must also be unambiguous (its own part is
clearly the nearest). A label that finds no legal spot next to its part(s) goes to the nearest free spot that a
straight leader line (ending in a dot at the part) can reach without crossing a pad or other silk. Order: pin-1 /
cathode marks, LEDs, edge connectors, title, Tag-Connects, top specials, IC / inductor / diode refdes, 0R links,
bring-up legend (bottom, test pads kept clear), test points, bottom specials, passive refdes and group labels.
"""
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
import pcbnew
import yaml
from scipy import ndimage

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from pcbgeom import ORIGIN, H, W, mm  # noqa: E402

CFG_PATH = HW / "pcb" / "silk.yaml"
G = 0.05
NX, NY = int(round(W / G)), int(round(H / G))
EDGE_PARTS = ("J401", "J501", "J502")      # mechanical owner: never modified here, only read


def P(x, y):
    return pcbnew.VECTOR2I(mm(float(ORIGIN[0] + x)), mm(float(ORIGIN[1] + y)))


def bbmm(b):
    return (pcbnew.ToMM(b.GetLeft()) - ORIGIN[0], pcbnew.ToMM(b.GetTop()) - ORIGIN[1],
            pcbnew.ToMM(b.GetRight()) - ORIGIN[0], pcbnew.ToMM(b.GetBottom()) - ORIGIN[1])


def ink(item):
    if isinstance(item, pcbnew.PCB_TEXT):
        return bbmm(item.GetEffectiveTextShape().BBox())
    return bbmm(item.GetBoundingBox())


def union(bbs):
    bbs = list(bbs)
    return (min(b[0] for b in bbs), min(b[1] for b in bbs), max(b[2] for b in bbs), max(b[3] for b in bbs))


def grow(b, d):
    return (b[0] - d, b[1] - d, b[2] + d, b[3] + d)


def gap(a, b):
    dx = max(0.0, b[0] - a[2], a[0] - b[2])
    dy = max(0.0, b[1] - a[3], a[1] - b[3])
    return math.hypot(dx, dy)


def refkey(r):
    m = re.match(r"([A-Z]+)(\d+)$", r)
    return (m.group(1), int(m.group(2))) if m else (r, 0)


def expand_refs(spec, existing):
    out = []
    for tok in spec.split():
        if "-" in tok:
            a, b = tok.split("-")
            pa, na = refkey(a)
            _, nb = refkey(b)
            out += [r for r in existing if refkey(r)[0] == pa and na <= refkey(r)[1] <= nb]
        elif tok in existing:
            out.append(tok)
    return sorted(set(out), key=refkey)


def compact(refs, existing):
    """['C1','C2','C3','C7'] -> 'C1-C3 C7' (runs over the refs that exist on the board)"""
    order = sorted(existing, key=refkey)
    idx = {r: i for i, r in enumerate(order)}
    refs = sorted(refs, key=lambda r: idx[r])
    out, run = [], []
    for r in refs:
        if run and idx[r] == idx[run[-1]] + 1 and refkey(r)[0] == refkey(run[-1])[0]:
            run.append(r)
        else:
            if run:
                out.append(run)
            run = [r]
    if run:
        out.append(run)
    return " ".join(r[0] if len(r) == 1 else (f"{r[0]}/{r[1]}" if len(r) == 2 else f"{r[0]}-{r[-1]}")
                    for r in out)


def git_info():
    try:
        s = subprocess.run(["git", "log", "-1", "--format=%cs %h"], cwd=HW, capture_output=True, text=True,
                           check=True).stdout.split()
        return s[0], s[1]
    except Exception:
        return "nodate", "nogit"


class Side:
    """occupancy raster of one silk layer"""
    def __init__(self, flipped, edge):
        self.flipped = flipped
        self.hard = np.zeros((NY, NX), bool)
        self.via = np.zeros((NY, NX), np.int16)
        e = int(math.ceil(edge / G))
        self.hard[:e, :] = self.hard[-e:, :] = True
        self.hard[:, :e] = self.hard[:, -e:] = True

    @staticmethod
    def _ix(b):
        return (max(0, int(math.floor(b[0] / G))), max(0, int(math.floor(b[1] / G))),
                min(NX, int(math.ceil(b[2] / G))), min(NY, int(math.ceil(b[3] / G))))

    def mark(self, b, d=0.0):
        i0, j0, i1, j1 = self._ix(grow(b, d))
        self.hard[j0:j1, i0:i1] = True

    def free(self, b):
        if b[0] < 0 or b[1] < 0 or b[2] > W or b[3] > H:
            return False
        i0, j0, i1, j1 = self._ix(b)
        return not self.hard[j0:j1, i0:i1].any()

    def mark_seg(self, a, b, d):
        n = max(2, int(math.hypot(b[0] - a[0], b[1] - a[1]) / G) + 1)
        for k in range(n + 1):
            x, y = a[0] + (b[0] - a[0]) * k / n, a[1] + (b[1] - a[1]) * k / n
            self.mark((x, y, x, y), d)

    def vias(self, b):
        i0, j0, i1, j1 = self._ix(grow(b, 0.15))
        return int(self.via[j0:j1, i0:i1].sum())


class Block:
    """silk primitives in viewer coordinates (as seen from the side they are on), relative to an origin"""
    def __init__(self, sk, side):
        self.sk, self.side, self.items = sk, side, []

    def text(self, s, x=0.0, y=0.0, h=None, t=None, align="c", angle=0, knockout=False):
        self.items.append(("text", s, x, y, h or self.sk.h, t or max(self.sk.t, (h or self.sk.h) * 0.15),
                           align, angle, knockout))
        return self

    def poly(self, pts):
        self.items.append(("poly", pts))
        return self

    def rect(self, b, w):
        self.items.append(("rect", b, w))
        return self

    def seg(self, a, b, w):
        self.items.append(("seg", a, b, w))
        return self

    def make(self, board, ox, oy):
        flip = self.side.flipped
        layer = pcbnew.B_SilkS if flip else pcbnew.F_SilkS
        X = (lambda x: ox - x) if flip else (lambda x: ox + x)
        out = []
        for it in self.items:
            if it[0] == "text":
                _, s, x, y, h, t, align, angle, ko = it
                o = pcbnew.PCB_TEXT(board)
                o.SetText(s)
                o.SetLayer(layer)
                o.SetMirrored(flip)
                o.SetTextSize(pcbnew.VECTOR2I(mm(h), mm(h)))
                o.SetTextThickness(mm(t))
                o.SetHorizJustify({"l": pcbnew.GR_TEXT_H_ALIGN_LEFT, "c": pcbnew.GR_TEXT_H_ALIGN_CENTER,
                                   "r": pcbnew.GR_TEXT_H_ALIGN_RIGHT}[align])
                o.SetVertJustify(pcbnew.GR_TEXT_V_ALIGN_CENTER)
                o.SetTextAngleDegrees(angle)
                if ko:
                    o.SetIsKnockout(True)
                o.SetPosition(P(X(x), oy + y))
            else:
                o = pcbnew.PCB_SHAPE(board)
                o.SetLayer(layer)
                if it[0] == "poly":
                    o.SetShape(pcbnew.SHAPE_T_POLY)
                    o.SetPolyPoints([P(X(x), oy + y) for x, y in it[1]])
                    o.SetFilled(True)
                    o.SetWidth(mm(0.05))
                elif it[0] == "seg":
                    o.SetShape(pcbnew.SHAPE_T_SEGMENT)
                    o.SetStart(P(X(it[1][0]), oy + it[1][1]))
                    o.SetEnd(P(X(it[2][0]), oy + it[2][1]))
                    o.SetWidth(mm(it[3]))
                else:
                    b, w = it[1], it[2]
                    o.SetShape(pcbnew.SHAPE_T_RECT)
                    o.SetStart(P(X(b[0]), oy + b[1]))
                    o.SetEnd(P(X(b[2]), oy + b[3]))
                    o.SetFilled(False)
                    o.SetWidth(mm(w))
            out.append(o)
        return out

    def bbox(self):
        """viewer-relative ink box (measured on the real KiCad objects at origin 0, 0)"""
        b = union(ink(o) for o in self.make(self.sk.board, 0.0, 0.0))
        return (-b[2], b[1], -b[0], b[3]) if self.side.flipped else b

    def ink_local(self):
        return self.bbox()


class Silk:
    def __init__(self, board, cfg):
        self.board, self.cfg = board, cfg
        st = cfg["style"]
        self.h, self.t = st["h"], st["t"]
        self.cl = cfg["clearance"]
        self.fps = {fp.GetReference(): fp for fp in board.GetFootprints()}
        self.refs = sorted(self.fps, key=refkey)
        self.sides = {False: Side(False, self.cl["edge"]), True: Side(True, self.cl["edge"])}
        self.placed = []                       # (kind, key, text, side, bbox)
        self.missing = []
        self.added = []                        # board objects added by try_place (for rollback)

    def snapshot(self):
        return ({s: S.hard.copy() for s, S in self.sides.items()}, len(self.placed), len(self.added),
                len(self.missing))

    def restore(self, snap):
        hard, n_placed, n_added, n_missing = snap
        for s, h in hard.items():
            self.sides[s].hard = h
        for o in self.added[n_added:]:
            self.board.Remove(o)
        del self.added[n_added:], self.placed[n_placed:], self.missing[n_missing:]

    # ---------- geometry of the parts ----------
    def pads_bb(self, fp):
        return [bbmm(p.GetBoundingBox()) for p in fp.Pads()]

    def body(self, fp):
        fab = pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab
        bs = [ink(g) for g in fp.GraphicalItems() if g.GetLayer() == fab and not isinstance(g, pcbnew.PCB_TEXT)]
        if bs:
            return union(bs)
        cy = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
        if cy.OutlineCount():
            return bbmm(cy.BBox())
        return union(self.pads_bb(fp)) if fp.Pads() else None

    def extent(self, fp):
        bs = self.pads_bb(fp)
        b = self.body(fp)
        if b:
            bs.append(b)
        return union(bs)

    def build_parts(self):
        self.parts = {False: [], True: []}
        for r, fp in self.fps.items():
            if r.startswith("H"):
                continue
            self.parts[fp.IsFlipped()].append((r, self.extent(fp)))
        self.ext = {s: np.array([e for _, e in v]) for s, v in self.parts.items()}
        self.extref = {s: [r for r, _ in v] for s, v in self.parts.items()}

    # ---------- preparation ----------
    def prepare(self):
        small = ("R_0", "C_0", "L_0")
        for r, fp in self.fps.items():
            fp.Value().SetVisible(False)
            if r in EDGE_PARTS:
                fp.Reference().SetLayer(pcbnew.F_Fab)
                continue
            fab = pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab
            ref = fp.Reference()
            ref.SetLayer(fab)
            name = str(fp.GetFPID().GetLibItemName())
            sz = 0.5 if any(name.startswith(k) for k in small) or r.startswith("TP") else 0.8
            ref.SetTextSize(pcbnew.VECTOR2I(mm(sz), mm(sz)))
            ref.SetTextThickness(mm(max(0.08, sz * 0.15)))
            for g in fp.GraphicalItems():
                if g.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                    continue
                # passives / diodes / test pads: body silk to fab (our own marks replace it); IC pin-1 triangles
                # too (replaced by the uniform pin-1 dot)
                if (any(name.startswith(k) for k in small) or r[0] in "DT" or r.startswith("FB")
                        or isinstance(g, pcbnew.PCB_TEXT) or g.GetShape() == pcbnew.SHAPE_T_POLY):
                    g.SetLayer(fab)
            if r.startswith("TP") and not any(isinstance(g, pcbnew.PCB_TEXT) and g.GetLayer() == pcbnew.B_Fab
                                              and g.GetText() == r[2:] for g in fp.GraphicalItems()):
                t = pcbnew.PCB_TEXT(fp)
                t.SetText(r[2:])
                t.SetLayer(pcbnew.B_Fab)
                t.SetMirrored(True)
                t.SetTextSize(pcbnew.VECTOR2I(mm(0.5), mm(0.5)))
                t.SetTextThickness(mm(0.08))
                p = fp.GetPosition()
                t.SetPosition(pcbnew.VECTOR2I(p.x, p.y + mm(1.0)))
                fp.Add(t)
        self.build_parts()
        # obstacles
        pad_cl = self.cl["pad"]
        for r, fp in self.fps.items():
            for p in fp.Pads():
                b = bbmm(p.GetBoundingBox())
                drilled = p.GetDrillSize().x > 0
                for s, mlay in ((False, pcbnew.F_Mask), (True, pcbnew.B_Mask)):
                    if drilled or p.IsOnLayer(mlay):
                        exp = pcbnew.ToMM(p.GetSolderMaskExpansion(mlay)) if p.IsOnLayer(mlay) else 0.0
                        self.sides[s].mark(b, pad_cl + max(0.0, exp))
            if not r.startswith(("H", "TP")):
                b = self.body(fp)
                if b:
                    self.sides[fp.IsFlipped()].mark(b, self.cl["body"])
        for r in self.cfg.get("keepout_top", []):
            fp = self.fps[r]
            cy = fp.GetCourtyard(pcbnew.F_CrtYd)
            self.sides[False].mark(bbmm(cy.BBox()) if cy.OutlineCount() else self.extent(fp), 0.3)
        for t in self.board.GetTracks():
            if t.GetClass() == "PCB_VIA":
                x, y = pcbnew.ToMM(t.GetPosition().x) - ORIGIN[0], pcbnew.ToMM(t.GetPosition().y) - ORIGIN[1]
                i, j = int(x / G), int(y / G)
                if 0 <= i < NX and 0 <= j < NY:
                    for s in (False, True):
                        self.sides[s].via[j, i] += 1
        # surviving footprint silk: drop what touches a pad or another body, the rest is an obstacle
        pads = {s: [] for s in (False, True)}
        for r, fp in self.fps.items():
            for p in fp.Pads():
                for s, mlay in ((False, pcbnew.F_Mask), (True, pcbnew.B_Mask)):
                    if p.GetDrillSize().x > 0 or p.IsOnLayer(mlay):
                        pads[s].append(bbmm(p.GetBoundingBox()))
        for r, fp in self.fps.items():
            for g in fp.GraphicalItems():
                if g.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                    continue
                s = g.GetLayer() == pcbnew.B_SilkS
                b = ink(g)
                bad = any(gap(b, pb) < pad_cl for pb in pads[s]) or any(
                    o != r and gap(b, e) < 0.05 for o, e in self.parts[s])
                if bad:
                    g.SetLayer(pcbnew.B_Fab if s else pcbnew.F_Fab)
                else:
                    self.sides[s].mark(b, self.cl["silk"])

    # ---------- search ----------
    def try_place(self, kind, key, variants, side, cands, ok=None, required=True, margin=0.0):
        """variants: list of Block builders (callables -> Block); cands(bb_w, bb_h) -> [(cx, cy, score)];
        margin: extra free space kept around the item (title, legend)"""
        S = self.sides[side]
        best = None
        for vi, mk in enumerate(variants):
            blk = mk()
            rb = blk.bbox()
            w, h = rb[2] - rb[0], rb[3] - rb[1]
            for cx, cy, sc in cands(w, h):
                b = (cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2)
                cost = sc + vi * 1.5 + self.cfg["via_cost"] * S.vias(b)
                if best is not None and cost >= best[0]:
                    continue
                if not S.free(grow(b, margin) if margin else b) or (ok and not ok(b)):
                    continue
                best = (cost, blk, rb, b)
        if best is None:
            if required:
                self.missing.append((kind, key))
                print(f"silk: no room for {kind} {key}")
            return None
        _, blk, rb, b = best
        # block origin so that its box lands on b (viewer coords; mirrored on the bottom)
        oy = b[1] - rb[1]
        ox = (b[2] + rb[0]) if side else (b[0] - rb[0])
        objs = blk.make(self.board, ox, oy)
        for o in objs:
            self.board.Add(o)
        self.added += objs
        S.mark(b, self.cl["silk"] + margin)
        txt = " ".join(it[1] for it in blk.items if it[0] == "text")
        self.placed.append((kind, key, txt, side, b))
        return b

    def leader_place(self, kind, key, variants, side, refs, required=True, rmax=16.0, maxlen=14.0, max_segs=2):
        """fallback for a label with no legal spot next to its part(s): the cheapest free spot (leader length +
        a little distance from the parts) joined to one of the parts by a leader. The leader is routed on a 0.1 mm
        grid through board that is clear of pads (+ clearance) and other silk, then pulled straight (few segments);
        it ends next to the part, with a dot where there is room."""
        S = self.sides[side]
        lw, dot = self.cfg["style"]["leader"], self.cfg["style"]["leader_dot"]
        exts = [self.extent(self.fps[r]) for r in refs]
        U = union(exts)
        cx, cy = (U[0] + U[2]) / 2, (U[1] + U[3]) / 2
        f = 2                                    # coarse grid = f * G
        C = G * f
        bad = ndimage.binary_dilation(S.hard, iterations=int(math.ceil(lw / 2 / G)) + 1)
        ny, nx = NY // f, NX // f
        badc = bad[:ny * f, :nx * f].reshape(ny, f, nx, f).any(axis=(1, 3))
        free_c = ~badc
        # leader ends: clear cells within 0.7 mm of a labelled part, nearer to it than to any other part
        yy, xx = np.mgrid[0:ny, 0:nx]
        px, py = (xx + 0.5) * C, (yy + 0.5) * C

        def dist_to(B):
            d = np.full(px.shape, 99.0)
            for e in B:
                dx = np.maximum(0, np.maximum(e[0] - px, px - e[2]))
                dy = np.maximum(0, np.maximum(e[1] - py, py - e[3]))
                d = np.minimum(d, np.hypot(dx, dy))
            return d
        win = grow(U, maxlen + 2)
        own = dist_to(exts)
        cand_t = free_c & (own <= 0.7)
        if not cand_t.any():
            if required:
                self.missing.append((kind, key))
                print(f"silk: no room for {kind} {key} (no leader target)")
            return None
        E, R = self.ext[side], self.extref[side]
        oth = dist_to([e for e, r in zip(E, R) if r not in refs and gap(e, U) < 2.0])
        tgt = cand_t & (oth >= own + 0.1)
        if not tgt.any():
            if required:
                self.missing.append((kind, key))
                print(f"silk: no room for {kind} {key} (ambiguous leader targets)")
            return None
        # multi-source Dijkstra over the free coarse cells inside a window around the parts
        i0, j0 = max(0, int(win[0] / C)), max(0, int(win[1] / C))
        i1, j1 = min(nx, int(win[2] / C) + 1), min(ny, int(win[3] / C) + 1)
        fw = free_c[j0:j1, i0:i1]
        h_, w_ = fw.shape
        idx = np.arange(h_ * w_).reshape(h_, w_)
        rows, cols, wts = [], [], []
        for dj, di, wgt in ((0, 1, 1.0), (1, 0, 1.0), (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2))):
            a_ = fw[max(0, -dj):h_ - max(0, dj), max(0, -di):w_ - max(0, di)]
            b_ = fw[max(0, dj):, max(0, di):][:a_.shape[0], :a_.shape[1]] if di >= 0 else \
                fw[dj:, :w_ + di][:a_.shape[0], :a_.shape[1]]
            ia = idx[max(0, -dj):h_ - max(0, dj), max(0, -di):w_ - max(0, di)]
            ib = (idx[max(0, dj):, max(0, di):] if di >= 0 else idx[dj:, :w_ + di])[:a_.shape[0], :a_.shape[1]]
            m = a_ & b_
            rows.append(ia[m]), cols.append(ib[m]), wts.append(np.full(m.sum(), wgt * C))
        from scipy.sparse import coo_matrix
        from scipy.sparse.csgraph import dijkstra
        rows, cols, wts = np.concatenate(rows), np.concatenate(cols), np.concatenate(wts)
        g = coo_matrix((wts, (rows, cols)), shape=(h_ * w_, h_ * w_)).tocsr()
        src = idx[tgt[j0:j1, i0:i1]]
        dist, pred, _ = dijkstra(g, directed=False, indices=src, min_only=True, return_predecessors=True,
                                 limit=maxlen)
        dist = dist.reshape(h_, w_)

        def legal_line(p, t):
            n = max(2, int(math.hypot(t[0] - p[0], t[1] - p[1]) / (C / 2)))
            k = np.arange(n + 1) / n
            ii = np.clip(((p[0] + (t[0] - p[0]) * k) / C).astype(int), 0, nx - 1)
            jj = np.clip(((p[1] + (t[1] - p[1]) * k) / C).astype(int), 0, ny - 1)
            return free_c[jj, ii].all()
        best = None
        for vi, mk in enumerate(variants):
            blk = mk()
            rb = blk.bbox()
            w, h = rb[2] - rb[0], rb[3] - rb[1]
            for x, y, sc in sorted(self.near(cx, cy, r=rmax, step=0.25)(w, h), key=lambda c: c[2]):
                base = 0.2 * sc + vi * 1.0
                if best is not None and base + 0.5 >= best[0]:
                    break
                b = (x - w / 2, y - h / 2, x + w / 2, y + h / 2)
                if not S.free(b):
                    continue
                # ring of coarse cells just outside the box: where the leader leaves it
                bi0, bj0 = int((b[0] - 0.15) / C) - i0, int((b[1] - 0.15) / C) - j0
                bi1, bj1 = int((b[2] + 0.15) / C) - i0, int((b[3] + 0.15) / C) - j0
                if bi0 < 0 or bj0 < 0 or bi1 >= w_ or bj1 >= h_:
                    continue
                ring = np.concatenate([dist[bj0, bi0:bi1 + 1], dist[bj1, bi0:bi1 + 1],
                                       dist[bj0:bj1 + 1, bi0], dist[bj0:bj1 + 1, bi1]])
                rj = np.concatenate([np.full(bi1 - bi0 + 1, bj0), np.full(bi1 - bi0 + 1, bj1),
                                     np.arange(bj0, bj1 + 1), np.arange(bj0, bj1 + 1)])
                ri = np.concatenate([np.arange(bi0, bi1 + 1), np.arange(bi0, bi1 + 1),
                                     np.full(bj1 - bj0 + 1, bi0), np.full(bj1 - bj0 + 1, bi1)])
                ring = np.where(ring < 0.6, np.inf, ring)   # a leader shorter than its end dot reads as a stray dot
                k = int(np.argmin(ring))
                if not np.isfinite(ring[k]):
                    continue
                cost = base + ring[k] + 0.4
                if best is None or cost < best[0]:
                    best = (cost, blk, rb, b, rj[k], ri[k])
        if best is None:
            if required:
                self.missing.append((kind, key))
                print(f"silk: no room for {kind} {key} (leader)")
            return None
        _, blk, rb, b, sj, si = best
        # path back to the part, then string-pulled into straight segments
        path = []
        n = sj * w_ + si
        while n >= 0:
            j, i = divmod(n, w_)
            path.append(((i + i0 + 0.5) * C, (j + j0 + 0.5) * C))
            n = pred[n]
        # start on the frame of a boxed label; a bare text label keeps 0.15 mm of air (silk text touching a line is a
        # silk_overlap DRC error)
        p0 = path[0]
        start = (min(max(p0[0], b[0]), b[2]), min(max(p0[1], b[1]), b[3]))
        if not any(it[0] == "rect" for it in blk.items):
            dx, dy = p0[0] - start[0], p0[1] - start[1]
            d = math.hypot(dx, dy)
            if d > 1e-6:
                k = min(0.15, d * 0.9) / d
                start = (start[0] + dx * k, start[1] + dy * k)
        pts = [start]
        k = 0
        while k < len(path) - 1:
            far = k + 1
            for m in range(len(path) - 1, k, -1):
                if legal_line(path[k] if k else path[0], path[m]):
                    far = m
                    break
            pts.append(path[far])
            k = far
        if len(pts) > max_segs + 1 or \
                sum(math.hypot(b_[0] - a_[0], b_[1] - a_[1]) for a_, b_ in zip(pts, pts[1:])) < 0.8:
            if required:
                self.missing.append((kind, key))
                print(f"silk: no room for {kind} {key} (leader too winding or too short)")
            return None                          # more than two segments: a winding leader reads worse than none
        if len(pts) == 2 and math.hypot(pts[1][0] - pts[0][0], pts[1][1] - pts[0][1]) < 0.3:
            pts[1] = (pts[0][0] + (pts[1][0] - pts[0][0]) * 2, pts[0][1] + (pts[1][1] - pts[0][1]) * 2)
        oy = b[1] - rb[1]
        ox = (b[2] + rb[0]) if side else (b[0] - rb[0])
        objs = blk.make(self.board, ox, oy)
        lb = Block(self, S)
        for a_, b_ in zip(pts, pts[1:]):
            lb.seg(a_, b_, lw)
        t = pts[-1]
        r = dot / 2
        dot_ok = S.free((t[0] - r - 0.05, t[1] - r - 0.05, t[0] + r + 0.05, t[1] + r + 0.05))
        if dot_ok:
            lb.poly([(t[0] + r * math.cos(a * math.pi / 8), t[1] + r * math.sin(a * math.pi / 8))
                     for a in range(16)])
        if side:
            lb.items = [("seg", (W - it[1][0], it[1][1]), (W - it[2][0], it[2][1]), it[3]) if it[0] == "seg" else
                        ("poly", [(W - x, y) for x, y in it[1]]) for it in lb.items]
        objs += lb.make(self.board, W if side else 0.0, 0.0)
        for o in objs:
            self.board.Add(o)
        self.added += objs
        S.mark(b, self.cl["silk"])
        for a_, b_ in zip(pts, pts[1:]):
            S.mark_seg(a_, b_, lw / 2 + self.cl["silk"])
        if dot_ok:
            S.mark((t[0] - r, t[1] - r, t[0] + r, t[1] + r), self.cl["silk"])
        txt = " ".join(it[1] for it in blk.items if it[0] == "text")
        self.placed.append((kind, key, txt, side, b))
        self.placed.append(("leader", key, "", side, union((x, y, x, y) for x, y in pts)))
        return b

    @staticmethod
    def around(ext, gaps=(0.15, 0.3, 0.5, 0.75, 1.0, 1.4), step=0.25):
        x0, y0, x1, y1 = ext
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2

        def gen(w, h):
            out = []
            for g in gaps:
                sx = (x1 - x0) / 2 + w / 2 + g
                sy = (y1 - y0) / 2 + h / 2 + g
                nx = int(((x1 - x0) / 2 + w / 2) / step) + 1
                ny = int(((y1 - y0) / 2 + h / 2) / step) + 1
                for k in range(-nx, nx + 1):
                    out += [(cx + k * step, cy - sy, g + 0.4 * abs(k * step)),
                            (cx + k * step, cy + sy, g + 0.1 + 0.4 * abs(k * step))]
                for k in range(-ny, ny + 1):
                    out += [(cx + sx, cy + k * step, g + 0.2 + 0.4 * abs(k * step)),
                            (cx - sx, cy + k * step, g + 0.3 + 0.4 * abs(k * step))]
            return out
        return gen

    @staticmethod
    def near(x, y, r=6.0, step=0.25):
        def gen(w, h):
            n = int(r / step)
            return [(x + i * step, y + j * step, math.hypot(i * step, j * step))
                    for i in range(-n, n + 1) for j in range(-n, n + 1) if math.hypot(i, j) * step <= r]
        return gen

    def unambiguous(self, side, own, maxgap, margin=0.25, allow=()):
        E, R = self.ext[side], self.extref[side]
        oe = self.extent(self.fps[own]) if isinstance(own, str) else own
        mask = np.array([r != own and r not in allow for r in R])

        def ok(b):
            g0 = gap(b, oe)
            if g0 > maxgap:
                return False
            dx = np.maximum(0, np.maximum(E[:, 0] - b[2], b[0] - E[:, 2]))
            dy = np.maximum(0, np.maximum(E[:, 1] - b[3], b[1] - E[:, 3]))
            d = np.hypot(dx, dy)[mask]
            return d.size == 0 or d.min() >= g0 + margin
        return ok

    def blk(self, side, s, h=None, box=False, align="c", angle=0):
        def mk():
            b = Block(self, self.sides[side]).text(s, h=h, align=align, angle=angle)
            if box:
                ib = b.bbox()
                b.rect(grow(ib, 0.3), self.cfg["style"]["frame"])
            return b
        return mk

    # ---------- marks ----------
    def dot(self, fp, pad1, others, body):
        side = fp.IsFlipped()
        S = self.sides[side]
        px, py = [pcbnew.ToMM(v) - o for v, o in zip((pad1.GetPosition().x, pad1.GetPosition().y), ORIGIN)]
        r = self.cfg["style"]["dot"] / 2
        best = None
        for i in range(-36, 37):
            for j in range(-36, 37):
                x, y = px + i * 0.05, py + j * 0.05
                d1 = math.hypot(x - px, y - py)
                if d1 > 1.8 or (best and d1 >= best[0]):
                    continue
                b = (x - r, y - r, x + r, y + r)
                if body and gap(b, body) < 0.05:
                    continue
                if not S.free(b):
                    continue
                if others and min(math.hypot(x - ox, y - oy) for ox, oy in others) < d1 + 0.1:
                    continue
                best = (d1, x, y, b)
        if not best:
            self.missing.append(("pin1", fp.GetReference()))
            print(f"silk: no room for a pin-1 dot on {fp.GetReference()}")
            return
        _, x, y, b = best
        c = pcbnew.PCB_SHAPE(self.board)
        c.SetShape(pcbnew.SHAPE_T_CIRCLE)
        c.SetFilled(True)
        c.SetWidth(mm(0.1))
        c.SetLayer(pcbnew.B_SilkS if side else pcbnew.F_SilkS)
        c.SetCenter(P(x, y))
        c.SetEnd(P(x + r - 0.05, y))
        self.board.Add(c)
        S.mark(b, self.cl["silk"])
        self.placed.append(("pin1", fp.GetReference(), "", side, b))

    def cathode(self, fp):
        side = fp.IsFlipped()
        S = self.sides[side]
        pads = {p.GetNumber(): p for p in fp.Pads() if p.GetNumber()}
        k = pads.get("1") or pads.get("K")
        a = pads.get("2") or pads.get("A")
        if not (k and a):
            return
        kb, ab = bbmm(k.GetBoundingBox()), bbmm(a.GetBoundingBox())
        kc = ((kb[0] + kb[2]) / 2, (kb[1] + kb[3]) / 2)
        ac = ((ab[0] + ab[2]) / 2, (ab[1] + ab[3]) / 2)
        horiz = abs(kc[0] - ac[0]) >= abs(kc[1] - ac[1])
        sgn = 1 if (kc[0] - ac[0] if horiz else kc[1] - ac[1]) > 0 else -1
        w = 0.15
        for step in range(0, 10):
            off = self.cl["pad"] + 0.02 + w / 2 + step * 0.05
            if horiz:
                x = (kb[2] if sgn > 0 else kb[0]) + sgn * off
                b = (x - w / 2, kb[1], x + w / 2, kb[3])
            else:
                y = (kb[3] if sgn > 0 else kb[1]) + sgn * off
                b = (kb[0], y - w / 2, kb[2], y + w / 2)
            if S.free(b):
                s = pcbnew.PCB_SHAPE(self.board)
                s.SetShape(pcbnew.SHAPE_T_RECT)
                s.SetFilled(True)
                s.SetWidth(0)
                s.SetLayer(pcbnew.B_SilkS if side else pcbnew.F_SilkS)
                s.SetStart(P(b[0], b[1]))
                s.SetEnd(P(b[2], b[3]))
                self.board.Add(s)
                S.mark(b, self.cl["silk"])
                self.placed.append(("cathode", fp.GetReference(), "", side, b))
                return
        p1 = k
        self.dot(fp, p1, [((ab[0] + ab[2]) / 2, (ab[1] + ab[3]) / 2)], None)

    def marks(self):
        for r, fp in self.fps.items():
            if r in EDGE_PARTS:
                continue
            if r[0] in "UY" or r in self.cfg["tagconnect"]:
                p1 = next((p for p in fp.Pads() if p.GetNumber() in ("1", "A1")), None)
                if p1 is None:
                    continue
                others = [(pcbnew.ToMM(p.GetPosition().x) - ORIGIN[0], pcbnew.ToMM(p.GetPosition().y) - ORIGIN[1])
                          for p in fp.Pads() if p.GetNumber() not in ("1", "A1", "") and
                          (p.GetPosition() - p1.GetPosition()).EuclideanNorm() < mm(4)]
                body = None if r in self.cfg["tagconnect"] else self.body(fp)
                self.dot(fp, p1, others, body)
            elif r[0] == "D":
                self.cathode(fp)

    # ---------- content ----------
    def net_of(self, fp):
        return [p.GetNetname().split("/")[-1] for p in fp.Pads()]

    def edges(self):
        for e in self.cfg["edges"]:
            h = e.get("h", 1.2)
            west = e["arrow"] == "west"

            def variant(angle, e=e, h=h, west=west, refs=True):
                def mk():
                    b = Block(self, self.sides[False])
                    if angle == 0:
                        b.text(e["text"], 0, 0, h=h, t=0.16, align="l")
                        tb = b.bbox()
                        a = 0.45
                        if west:
                            x = tb[0] - 0.3
                            b.poly([(x, -a), (x, a), (x - 0.9, 0)])
                        else:
                            x = tb[2] + 0.3
                            b.poly([(x, -a), (x, a), (x + 0.9, 0)])
                        if refs:
                            b.text(e["refs"], tb[2] + (0.6 if west else 1.6), 0.05, align="l")
                    else:
                        b.text(e["text"], 0, 0, h=h, t=0.18, align="c", angle=90)
                        tb = b.bbox()
                        a = 0.55
                        x = tb[2] + 0.3
                        b.poly([(x, -a), (x, a), (x + 0.95, 0)])
                        if refs:
                            b.text(e["refs"], (tb[0] + tb[2]) / 2 - 0.0, tb[3] + 2.0, align="c", angle=90)
                    return b
                return mk
            angles = [0] if west else [0, 90]
            # full label (text, arrow, refdes) anywhere in reach first; the refdes-less form only as a fallback
            if not self.try_place("edge", e["text"], [variant(a) for a in angles], False,
                                  self.near(*e["near"], r=e.get("r", 8)), required=False):
                self.try_place("edge", e["text"], [variant(a, refs=False) for a in angles], False,
                               self.near(*e["near"], r=e.get("r", 8)))

    def title(self):
        c = self.cfg["title"]
        date, h = git_info()

        def mk():
            b = Block(self, self.sides[False])
            b.text(c["wordmark"], 0, 0, h=c["wordmark_h"], t=c.get("wordmark_t", 0.25), align="l",
                   knockout=c.get("knockout", False))
            wb = b.bbox()
            y = wb[3] + c.get("gap", 0.75)
            for ln in c["lines"]:
                b.text(ln.format(date=date, hash=h), wb[0] + c.get("indent", 0.0), y, align="l")
                y += c.get("pitch", 1.2)
            return b
        self.try_place("title", c["wordmark"], [mk], False, self.near(*c["near"], r=c.get("r", 14)),
                       margin=c.get("margin", 0.0))

    def leds(self):
        rx = re.compile(self.cfg["leds"]["net_re"])
        rows = []
        for r, fp in self.fps.items():
            if not r.startswith("D"):
                continue
            for n in self.net_of(fp):
                m = rx.search(n)
                if m:
                    p = fp.GetPosition()
                    rows.append((pcbnew.ToMM(p.y) - ORIGIN[1], pcbnew.ToMM(p.x) - ORIGIN[0], r, m.group(1)))
        rows.sort()
        # column of labels, one per LED row; LEDs sit side by side in a column, so this is one block
        groups = {}
        for y, x, r, f in rows:
            groups.setdefault(round(x, 1), []).append((y, r, f))
        for x, rs in groups.items():
            y0 = rs[0][0]

            def mk(rs=rs, y0=y0):
                b = Block(self, self.sides[False])
                for y, r, f in rs:
                    b.text(f, 0, y - y0, align="l")
                return b
            cand = lambda w, h, x=x, y0=y0, rs=rs: [(x + 1.0 + k * 0.1 + w / 2, (rs[0][0] + rs[-1][0]) / 2, k * 0.1)
                                                  for k in range(0, 160)]
            self.try_place("led", ",".join(r for _, r, _ in rs), [mk], False, cand)

    def tagconnects(self):
        for r, c in self.cfg["tagconnect"].items():
            fp = self.fps[r]
            s = fp.IsFlipped()
            ext = self.extent(fp)
            # next to the connector if a slot is left there (the test-point labels come first), else up to 3 mm off
            ok = self.unambiguous(s, r, 3.0)
            self.try_place("tc", r, [self.blk(s, f"{r} {c['label']}"), self.blk(s, f"{r}\n{c['label']}")], s,
                           self.around(ext, gaps=(0.15, 0.3, 0.5, 0.75, 1.0, 1.4, 1.8, 2.2, 2.6, 3.0)), ok)
            if c.get("pinout"):
                def mk(c=c, s=s):
                    b = Block(self, self.sides[s])
                    for i, ln in enumerate(c["pinout"]):
                        b.text(ln, 0, i * 1.15, align="l")
                    return b
                cands = self.around(ext, gaps=(0.3, 0.6, 1.0, 1.5, 2.0))
                cx, cy = (ext[0] + ext[2]) / 2, (ext[1] + ext[3]) / 2
                n = self.near(cx, cy, r=7)
                self.try_place("tcpin", r, [mk], s, lambda w, h, a=cands, n=n: a(w, h) + n(w, h),
                               self.unambiguous(s, r, 4.0, margin=0.0))

    def specials(self, which):
        for sp in self.cfg["special"]:
            side = sp["side"] == "bottom"
            if side != (which == "bottom"):
                continue
            ext = union(self.extent(self.fps[r]) for r in sp["refs"])
            texts = sp["text"]
            vs = [self.blk(side, t, box=sp.get("box", False)) for t in texts]
            ok = (lambda b, ext=ext: gap(b, ext) <= 2.5)
            cands = self.around(ext, gaps=(0.3, 0.6, 1.0, 1.5, 2.0))
            if "near" in sp:
                n = self.near(*sp["near"], r=4)
                a = cands
                cands = lambda w, h, a=a, n=n: a(w, h) + [(x, y, s + 0.5) for x, y, s in n(w, h)]
            key = "/".join(sp["refs"])
            if not self.try_place("special", key, vs, side, cands, ok, required=False):
                if side or not sp.get("below", True):
                    self.missing.append(("special", key))
                    print(f"silk: no room for special {key}")
                else:
                    self.pending_below.append(("special", key, sp["refs"], texts[0]))

    def cells(self):
        """regulator cells from placement.yaml: rail per cell (from the 0R link)"""
        pl = yaml.safe_load((HW / "pcb" / "placement.yaml").read_text())
        out = []
        for c in pl.get("cells", []):
            refs = c["refs"]
            link = self.fps.get(refs.get("LINK"))
            rail = None
            if link:
                ns = sorted(n.split("/")[-1] for n in self.net_of(link))
                rail = next((n for n in ns if n + "_REG" in ns), None)
            out.append((c["type"], refs, rail))
        return out

    def links(self):
        skip = set(self.cfg.get("links_skip", []))
        out = dict(self.cfg.get("links_extra", {}))
        for r, fp in self.fps.items():
            if not r.startswith("R") or r in skip or fp.GetValue() not in ("0", "0R"):
                continue
            ns = sorted(set(n.split("/")[-1] for n in self.net_of(fp)))
            rail = next((n for n in ns if n + "_REG" in ns), None)
            if rail:
                out[r] = rail
        return out

    def ic_labels(self, final=False):
        names = dict(self.cfg.get("names", {}))
        for typ, refs, rail in self.cells():
            if rail:
                names.setdefault(refs["U"], f"{rail} {'BUCK' if typ.startswith('buck') else 'LDO'}")
        skip = set(self.cfg["refdes_skip"])
        pre = tuple(self.cfg["refdes_prefixes"])
        todo = [r for r in self.refs if r.startswith(pre) and r not in skip and refkey(r)[0] in pre]
        todo.sort(key=lambda r: -((self.extent(self.fps[r])[2] - self.extent(self.fps[r])[0]) *
                                 (self.extent(self.fps[r])[3] - self.extent(self.fps[r])[1])))
        have = {k for kind, k, *_ in self.placed if kind in ("refdes", "below")}
        for r in todo:
            if r in have:
                continue
            fp = self.fps[r]
            s = fp.IsFlipped()
            vs = []
            if r in names:
                vs += [self.blk(s, f"{r} {names[r]}"), self.blk(s, f"{r}\n{names[r]}")]
            vs += [self.blk(s, r), self.blk(s, r, angle=90)]
            if self.try_place("refdes", r, vs, s, self.around(self.extent(fp)), self.unambiguous(s, r, 1.0),
                              required=False) or not final:
                continue
            if self.leader_place("refdes", r, vs[-2:], s, [r], maxlen=self.cfg["leader_max"], required=False):
                continue
            if r.startswith(tuple(self.cfg["below"]["prefixes"])):
                self.below("refdes", r, [r], f"{r} {names[r]}" if r in names else r, short=r)
            else:
                self.missing.append(("refdes", r))
                print(f"silk: no room for refdes {r} (Fab only)")

    def below(self, kind, key, refs, text, short=None):
        """last resort for a top-side label: the top is full around the part(s), so the label goes on the bottom
        directly beneath them, marked with a triangle (= on the top side, above); the legend explains the mark"""
        R = union(self.extent(self.fps[r]) for r in refs)
        if self.fps[refs[0]].IsFlipped():
            self.missing.append((kind, key))
            print(f"silk: no room for {kind} {key}")
            return None
        cx, cy = (R[0] + R[2]) / 2, (R[1] + R[3]) / 2
        mark = self.cfg["below"]["mark"]
        words = text.split(" ")
        outs = [f"{mark} {text}"] + [f"{mark} " + " ".join(words[:k]) + "\n" + " ".join(words[k:])
                                     for k in range(len(words) - 1, 0, -1)]
        if short and short != text:
            outs.append(f"{mark} {short}")
        # unboxed: the mark already sets these apart from the test-pad labels, and the bottom is shared with them
        vs = [self.blk(True, t, box=self.cfg["below"].get("box", False)) for t in outs]
        ok = lambda b: gap(b, R) <= self.cfg["below"]["max_gap"]
        got = self.try_place("below", key, vs, True, self.near(cx, cy, r=8.0, step=0.25), ok, required=False)
        if not got:
            self.missing.append((kind, key))
            print(f"silk: no room for {kind} {key} (top full, bottom too)")
        return got

    def link_labels(self):
        self.link_map = self.links()
        for r, rail in sorted(self.link_map.items(), key=lambda kv: refkey(kv[0])):
            fp = self.fps[r]
            s = fp.IsFlipped()
            vs = [self.blk(s, f"{r} {rail}"), self.blk(s, f"{r}\n{rail}"), self.blk(s, f"{r} {rail}", angle=90)]
            if not self.try_place("link", r, vs, s, self.around(self.extent(fp)), self.unambiguous(s, r, 0.8),
                                  required=False):
                if not self.leader_place("link", r, vs[:2], s, [r], maxlen=self.cfg["leader_max"], required=False):
                    # bottom fallback after the test-pad labels (they must stay next to their pads)
                    self.pending_below.append(("link", r, [r], f"{r} {rail}"))

    def group_variants(self, s, refs_txt, name):
        """boxed label text layouts: one line, name on its own line, refs wrapped over two lines"""
        toks = refs_txt.split()
        txt = f"{refs_txt} {name}".strip()
        outs = [txt]
        if name:
            outs.append(f"{refs_txt}\n{name}")
        if len(toks) > 1:
            k = (len(toks) + 1) // 2
            outs.append(" ".join(toks[:k]) + "\n" + " ".join(toks[k:]) + (f"\n{name}" if name else ""))
        words = txt.split(" ")
        for k in range(1, len(words)):
            v = " ".join(words[:k]) + "\n" + " ".join(words[k:])
            if v not in outs:
                outs.append(v)
        if name:
            outs.append(refs_txt)                # last resort next to the group: the refdes alone
        return [self.blk(s, t, box=True) for t in outs]

    def place_group(self, g, left, near_only=False):
        txt = compact(left, self.refs)
        s = self.fps[left[0]].IsFlipped()
        ext = union(self.extent(self.fps[r]) for r in left)
        vs = self.group_variants(s, txt, g["name"])
        cands = self.around(ext, gaps=(0.2, 0.4, 0.7, 1.0))
        if g.get("near"):
            a, n = cands, self.near(*g["near"], r=1.5)
            cands = lambda w, h, a=a, n=n: n(w, h) + a(w, h)
        # next to the group without a leader: close to a member and unambiguous for it (`allow`: parts that belong
        # with the group, e.g. the LEDs next to their resistors)
        exts = [self.extent(self.fps[r]) for r in left]
        E, R = self.ext[s], self.extref[s]
        allow = set(left) | set(expand_refs(g.get("allow", ""), self.refs))
        Eo = E[np.array([r not in allow for r in R])]

        def ok(b):
            g0 = min(gap(b, e) for e in exts)
            if g0 > 1.0:
                return False
            dx = np.maximum(0, np.maximum(Eo[:, 0] - b[2], b[0] - Eo[:, 2]))
            dy = np.maximum(0, np.maximum(Eo[:, 1] - b[3], b[1] - Eo[:, 3]))
            return np.hypot(dx, dy).min() >= g0 + 0.2
        key = g["name"] or txt
        if self.try_place("group", key, vs, s, cands, ok, required=False):
            return True
        if near_only:
            return False
        if self.leader_place("group", key, vs, s, left, required=False, maxlen=self.cfg["leader_max"]):
            return True
        return bool(self.below("group", key, left, f"{txt} {g['name']}".strip(), short=g["name"] or None))

    def passives(self):
        groups = list(self.cfg["groups"])
        for typ, refs, rail in self.cells():
            members = [v for k, v in refs.items() if k != "U" and v in self.fps]
            groups.append({"name": f"{rail or ''} {'buck' if typ.startswith('buck') else 'LDO'}".strip(),
                           "refs": " ".join(members), "near_ref": refs["U"]})
        done = {k for kind, k, *_ in self.placed if kind in ("refdes", "link")}
        done |= {r for kind, k, *_ in self.placed if kind in ("special", "below") for r in k.split("/")}
        claimed = set()
        for g in groups:
            g["members"] = [r for r in expand_refs(g["refs"], self.refs) if r not in claimed and r not in done]
            claimed |= set(g["members"])
        rest = [r for r in self.refs if refkey(r)[0] in ("C", "R") and r not in claimed and r not in done]
        self.cell_regs = {g["near_ref"] for g in groups if g.get("near_ref")}
        groups += [{"name": "", "members": [r]} for r in rest]
        groups.sort(key=lambda g: not g.get("only"))      # dense decoupling first: it has the least room
        self.covered = set(done)

        def singles(members):
            ok = []
            for r in members:
                fp = self.fps[r]
                s = fp.IsFlipped()
                vs = [self.blk(s, r), self.blk(s, r, angle=90)]
                if self.try_place("refdes", r, vs, s, self.around(self.extent(fp), gaps=(0.15, 0.3, 0.5)),
                                  self.unambiguous(s, r, 0.5, margin=0.3), required=False):
                    ok.append(r)
            return ok
        for g in groups:
            ms = g["members"]
            if not ms:
                continue
            if g.get("only"):
                if self.place_group(g, ms):
                    self.covered |= set(ms)
                else:
                    self.missing.append(("group", g["name"]))
                    print(f"silk: no room for group {g['name']}")
                continue
            snap = self.snapshot()
            got = singles(ms)
            left = [r for r in ms if r not in got]
            if not left:
                self.covered |= set(ms)
                continue
            if len(ms) > 1:
                # one group label for the whole group, right next to it, reads better than a mix of refdes and
                # a leftover label
                self.restore(snap)
                if self.place_group(g, ms, near_only=True):
                    self.covered |= set(ms)
                    continue
                got = singles(ms)
                left = [r for r in ms if r not in got]
            self.covered |= set(got)
            if self.place_group(g, left):
                self.covered |= set(left)
            else:
                self.missing.append(("group", g["name"] or left[0]))
                print(f"silk: no room for group {g['name'] or left[0]}")

    def tps(self):
        alias = self.cfg["tp_alias"]
        tps = [r for r in self.refs if r.startswith("TP")]
        pos = {r: self.extent(self.fps[r]) for r in tps}
        # most crowded first (rows of pads alternate above / below), then by position
        crowd = {r: sum(1 for o in tps if o != r and gap(pos[r], pos[o]) < 2.5) for r in tps}
        for r in sorted(tps, key=lambda r: (-crowd[r], pos[r][0], pos[r][1])):
            fp = self.fps[r]
            n = self.net_of(fp)[0]
            lab = alias.get(n, n)
            s = fp.IsFlipped()
            ext = self.extent(fp)
            vs = [self.blk(s, lab)]
            if self.try_place("tp", r, vs, s, self.around(ext, gaps=(0.1, 0.25, 0.4, 0.6), step=0.2),
                              self.unambiguous(s, r, 0.9, margin=0.1), required=False):
                continue
            # a little further out, still nearer to its own pad than to any other
            if self.try_place("tp", r, vs, s, self.around(ext, gaps=(0.1, 0.25, 0.4, 0.6, 0.8, 1.0, 1.2, 1.5),
                                                          step=0.1),
                              self.unambiguous(s, r, 1.6, margin=0.02), required=False):
                continue
            if not self.leader_place("tp", r, vs, s, [r], rmax=8.0, maxlen=6.0, max_segs=3, required=False):
                self.leader_place("tp", r, vs, s, [r], rmax=10.0, maxlen=9.0, max_segs=4)

    def legend(self):
        """bottom bring-up legend: rail table (rail, nominal voltage from the board's own divider values,
        isolating 0R link) + notes block; both keep the test pads clear so their labels still fit"""
        c = self.cfg["legend"]
        side = True
        S = self.sides[side]
        link_of = {}
        for r, rail in self.link_map.items():
            link_of.setdefault(rail, r)

        def val(r):
            v = self.fps[r].GetValue().lower().replace("k", "e3").replace("m", "e6")
            return float(v)
        rows = []
        for e in c["rails"]:
            v = e["vout"]
            if isinstance(v, list):
                v = v[0] * (1 + val(v[1]) / val(v[2]))
            rows.append((e["rail"], f"{v:.2f} V", e.get("via") or link_of.get(e["rail"], "-")))
        self.legend_rows = rows
        keep = [self.extent(fp) for r, fp in self.fps.items()
                if fp.IsFlipped() and (r.startswith("TP") or r in self.cfg["tagconnect"])]
        kd = c.get("tp_keepout", 1.3)
        ok = lambda b: all(gap(b, e) >= kd for e in keep)
        h = self.h

        def tw(t):
            return Block(self, S).text(t, align="l").bbox()[2]

        def table(pitch, rule):
            def mk():
                b = Block(self, S)
                hdr = c["table"]["header"]
                cols = [max(tw(x[i]) for x in rows + [tuple(hdr)]) for i in range(3)]
                gx = c["table"].get("col_gap", 0.9)
                xs = [0.0, cols[0] + gx, cols[0] + gx + cols[1] + gx]
                for i, t in enumerate(hdr):
                    b.text(t, xs[i], 0, align="l")
                y = pitch
                if rule:
                    y0 = h / 2 + 0.25
                    b.seg((0, y0), (xs[2] + cols[2], y0), self.cfg["style"]["frame"])
                    y = y0 + 0.25 + h / 2 + 0.1
                for nm, v, lk in rows:
                    for i, t in enumerate((nm, v, lk)):
                        b.text(t, xs[i], y, align="l")
                    y += pitch
                return b
            return mk
        vs = [table(p, rule) for rule in (True, False) for p in (1.2, 1.15, 1.1)]
        self.try_place("legend", "table", vs, side, self.near(*c["table"]["near"], r=40, step=0.25), ok)

        def notes(pitch, frame):
            def mk():
                b = Block(self, S)
                y = 0.0
                for ln in c["notes"]["lines"]:
                    b.text(ln, 0, y, align="l")
                    y += pitch
                if frame:
                    b.rect(grow(b.bbox(), 0.4), self.cfg["style"]["frame"])
                return b
            return mk
        vs = [notes(p, f) for f in (True, False) for p in (1.25, 1.15)]
        self.try_place("legend", "notes", vs, side, self.near(*c["notes"]["near"], r=40, step=0.25), ok)

    def run(self):
        self.prepare()
        self.marks()
        self.leds()
        self.edges()
        self.title()
        self.pending_below = []
        self.specials("top")
        self.link_labels()
        self.ic_labels()
        self.legend()
        self.tps()
        self.tagconnects()
        self.specials("bottom")
        for args in self.pending_below:
            self.below(*args)
        self.passives()
        self.ic_labels(final=True)
        return self


def apply(board, cfg_path=CFG_PATH):
    cfg = yaml.safe_load(Path(cfg_path).read_text())
    sk = Silk(board, cfg).run()
    allp = [r for r in sk.refs if refkey(r)[0] in ("C", "R")]
    unc = [r for r in allp if r not in sk.covered]
    if unc:
        print(f"silk: passives without refdes or group label: {unc}")
        sk.missing += [("passive", r) for r in unc]
    print(f"silk: {len(sk.placed)} items placed, {len(sk.missing)} missing")
    return sk


def strip(board):
    """remove the board-level silk of an earlier silk pass (footprint silk is re-judged by prepare())"""
    for d in list(board.Drawings()):
        if d.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
            board.Delete(d)


if __name__ == "__main__":
    # silk.py IN OUT            IN built with `build_pcb.py --no-silk`
    # silk.py --replace IN OUT  IN = a finished board: its silk is redone, copper and fills stay byte-identical
    args = [a for a in sys.argv[1:] if a != "--replace"]
    src, dst = args
    b = pcbnew.LoadBoard(src)
    if "--replace" in sys.argv:
        strip(b)
    apply(b)
    pcbnew.SaveBoard(dst, b)
