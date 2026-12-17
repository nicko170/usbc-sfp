"""Silkscreen policy (controller ruling 2026-12-16), applied after placement (MIT).

- Refdes on silk only for parts big enough to carry a legible one (ICs, connectors, oscillators,
  inductors, crystals, Tag-Connects): 0.8 mm high, 0.13 mm stroke (JLC minimum legible).
- Every other refdes moves to F.Fab/B.Fab (still in the assembly drawing and the viewer).
- Dense groups get one silk group label; LEDs, connectors and the board get readable labels.
- Test points get their number on B.SilkS (the pad itself is the label anchor).
silk_overlap and silk_over_copper are DRC errors (scripts/gen_project.py).
"""
import subprocess
import sys
from datetime import date
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb")]
from pcbgeom import ORIGIN, H, W, mm, pt  # noqa: E402

TEXT_H, TEXT_T = 0.8, 0.13
BIG = ("U", "J", "Y", "L")


def _style(t, h=TEXT_H, th=TEXT_T):
    t.SetTextSize(pcbnew.VECTOR2I(mm(h), mm(h)))
    t.SetTextThickness(mm(th))


def text(board, s, x, y, layer=pcbnew.F_SilkS, h=TEXT_H, angle=0, justify_left=False):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s)
    t.SetPosition(pt(x, y))
    t.SetLayer(layer)
    _style(t, h, max(TEXT_T, h * 0.15))
    t.SetTextAngleDegrees(angle)
    if layer in (pcbnew.B_SilkS,):
        t.SetMirrored(True)
    if justify_left:
        t.SetHorizJustify(pcbnew.GR_TEXT_H_ALIGN_LEFT)
    board.Add(t)
    return t


def git_hash():
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=HW, capture_output=True,
                              text=True, check=True).stdout.strip()
    except Exception:
        return "nogit"


SMALL_FP = ("R_0402", "R_0603", "R_0805", "C_0402", "C_0603", "L_0603", "L_0805")


def _bb(item):
    b = item.BBox() if isinstance(item, pcbnew.SHAPE_POLY_SET) else item.GetBoundingBox()
    return [pcbnew.ToMM(b.GetLeft()), pcbnew.ToMM(b.GetTop()), pcbnew.ToMM(b.GetRight()), pcbnew.ToMM(b.GetBottom())]


def _ov(a, b, g=0.15):
    return a[0] < b[2] + g and b[0] < a[2] + g and a[1] < b[3] + g and b[1] < a[3] + g


class Free:
    """crude occupancy model of one silk layer: pads (mask openings) + silk graphics + placed text"""
    def __init__(self, board, fps, flipped):
        self.obs = []
        for fp in fps.values():
            for p in fp.Pads():
                if p.IsOnLayer(pcbnew.B_Cu if flipped else pcbnew.F_Cu) or p.GetDrillSize().x > 0:
                    self.obs.append(_bb(p))
            if fp.IsFlipped() == flipped:
                cy = fp.GetCourtyard(pcbnew.B_CrtYd if flipped else pcbnew.F_CrtYd)
                if cy.OutlineCount():
                    self.obs.append(_bb(cy))
                for g in fp.GraphicalItems():
                    if g.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS) or g.GetClass() == "PCB_TEXT":
                        self.obs.append(_bb(g))
                self.obs.append(_bb(fp.Reference()))
        ox, oy = pcbnew.ToMM(pt(0, 0).x), pcbnew.ToMM(pt(0, 0).y)
        self.box = [ox + 0.3, oy + 0.3, ox + W - 0.3, oy + H - 0.3]

    def ok(self, b, ignore=None):
        if b[0] < self.box[0] or b[1] < self.box[1] or b[2] > self.box[2] or b[3] > self.box[3]:
            return False
        return not any(_ov(b, o) for o in self.obs if o != ignore)

    def place(self, t, cands, ignore=None):
        for x, y, ang in cands:
            t.SetPosition(pcbnew.VECTOR2I(mm(x), mm(y)))
            t.SetTextAngleDegrees(ang)
            b = _bb(t)
            if self.ok(b, ignore):
                self.obs.append(b)
                return True
        return False


def _cands(bb, d=0.7):
    x0, y0, x1, y1 = bb
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    out = [(cx, y0 - d, 0), (cx, y1 + d, 0), (x0 - d, cy, 90), (x1 + d, cy, 90)]
    for k in range(1, 6):
        out += [(cx + s * k * 0.8, y0 - d, 0) for s in (-1, 1)] + [(cx + s * k * 0.8, y1 + d, 0) for s in (-1, 1)]
        out += [(x0 - d, cy + s * k * 0.8, 90) for s in (-1, 1)] + [(x1 + d, cy + s * k * 0.8, 90) for s in (-1, 1)]
    return out


def apply(board, fps, labels):
    fps = {fp.GetReference(): fp for fp in board.GetFootprints()}     # board-owned wrappers
    for fp in fps.values():                          # dense passives: no body silk (fab layer keeps it)
        if any(k in str(fp.GetFPIDAsString()) for k in SMALL_FP):
            for g in fp.GraphicalItems():
                if g.GetLayer() == pcbnew.F_SilkS:
                    g.SetLayer(pcbnew.F_Fab)
                elif g.GetLayer() == pcbnew.B_SilkS:
                    g.SetLayer(pcbnew.B_Fab)
    free = {False: Free(board, fps, False), True: Free(board, fps, True)}
    for ref, fp in fps.items():
        r = fp.Reference()
        _style(r)
        fp.Value().SetVisible(False)
        big = ref.rstrip("0123456789") in BIG and not ref.startswith("TP")
        if ref.startswith("TP"):
            r.SetLayer(pcbnew.B_Fab)
            for g in fp.GraphicalItems():                    # TP ring -> fab; the number is the label
                if g.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS):
                    g.SetLayer(pcbnew.B_Fab)
            t = pcbnew.PCB_TEXT(fp)
            t.SetText(ref[2:])
            t.SetLayer(pcbnew.B_Fab)          # TP numbers: assembly/test drawing (no room on silk)
            t.SetMirrored(True)
            _style(t, 0.8, 0.13)
            p = fp.GetPosition()
            t.SetPosition(pcbnew.VECTOR2I(p.x, p.y + mm(1.3)))
            fp.Add(t)
            free[True].obs.append(_bb(t))
        elif not big or ref in ("J501", "J502"):
            r.SetLayer(pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab)
            _style(r, 0.5, 0.08)
        else:
            cy = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
            bb = _bb(cy) if cy.OutlineCount() else _bb(fp)
            fr = free[fp.IsFlipped()]
            if not fr.place(r, _cands(bb), ignore=bb):    # own courtyard may carry its refdes
                r.SetLayer(pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab)
    _fix_body_silk(board, fps, free)
    texts = [(fp.GetReference(), t) for fp in fps.values() for t in [fp.Reference()] +
             [g for g in fp.GraphicalItems() if g.GetClass() == "PCB_TEXT"]]
    for ref, fp in fps.items():                 # final pass: silk refdes clear of every other text
        r = fp.Reference()
        if r.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS):
            continue
        b = _bb(r)
        if any(o is not r and _ov(b, _bb(o), 0.16) for _, o in texts):
            r.SetLayer(pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab)
    for ref, fp in fps.items():                 # fab copies of ${REFERENCE} never sit on silk graphics
        for g in fp.GraphicalItems():
            if g.GetClass() == "PCB_TEXT" and g.GetLayer() in (pcbnew.F_Fab, pcbnew.B_Fab):
                if any(_ov(_bb(g), _bb(h), 0.16) for h in fp.GraphicalItems() if h.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS)):
                    g.SetLayer(pcbnew.Cmts_User)
    for s, x, y, layer, h, ang in labels(board, fps):
        t = text(board, s, x, y, layer, h, ang)
        fl = layer == pcbnew.B_SilkS
        ox, oy = ORIGIN
        if not free[fl].place(t, [(ox + x + dx, oy + y + dy, ang) for dy in (0, -1, 1, -2, 2, -3, 3, -4, -6, -8)
                                  for dx in (0, -2, 2, -4, 4, -8, 8, -12, 12)]):
            board.Remove(t)
            print(f"silk: no room for label {s!r}")


def _fix_body_silk(board, fps, free):
    """Footprint body silk that lands on a pad or another part's courtyard moves to Fab; a removed pin-1
    mark is replaced by a 0.3 mm silk dot at the nearest free spot next to pad 1."""
    pads = [(fp.GetReference(), _bb(p)) for fp in fps.values() for p in fp.Pads()]
    crt = {}
    for fp in fps.values():
        cy = fp.GetCourtyard(pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd)
        if cy.OutlineCount():
            crt[fp.GetReference()] = (fp.IsFlipped(), _bb(cy), _bb(fp.Reference()))
    others = []
    for fp in fps.values():
        for g in fp.GraphicalItems():
            if g.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS) or g.GetClass() == "PCB_TEXT":
                others.append((fp.GetReference(), _bb(g)))
        others.append((fp.GetReference(), _bb(fp.Reference())))
    for ref, fp in fps.items():
        lost_pin1 = False
        for g in fp.GraphicalItems():
            if g.GetLayer() not in (pcbnew.F_SilkS, pcbnew.B_SilkS) or g.GetClass() == "PCB_TEXT":
                continue
            b = _bb(g)
            hit = any(_ov(b, pb, 0.16) for _, pb in pads) or any(
                fl == fp.IsFlipped() and r != ref and (_ov(b, cb, 0.16) or _ov(b, rb, 0.16))
                for r, (fl, cb, rb) in crt.items())
            if hit:
                if g.GetShape() == pcbnew.SHAPE_T_POLY:
                    lost_pin1 = True
                g.SetLayer(pcbnew.B_Fab if fp.IsFlipped() else pcbnew.F_Fab)
        if lost_pin1:
            p1 = [p for p in fp.Pads() if p.GetNumber() in ("1", "A1")]
            if not p1:
                continue
            px, py = pcbnew.ToMM(p1[0].GetPosition().x), pcbnew.ToMM(p1[0].GetPosition().y)
            c = pcbnew.PCB_SHAPE(fp)
            c.SetShape(pcbnew.SHAPE_T_CIRCLE)
            c.SetFilled(True)
            c.SetWidth(mm(0.1))
            c.SetLayer(pcbnew.B_SilkS if fp.IsFlipped() else pcbnew.F_SilkS)
            fr = free[fp.IsFlipped()]
            ok = False
            # first clear of every other courtyard; in a tight cell the dot may sit in a neighbour's courtyard
            # margin (never on a pad, never on other silk): a 0.3 mm ink dot does not affect placement
            for strict in (True, False):
                for rad in (0.55, 0.7, 0.85, 1.0, 1.2):
                    for k in range(16):
                        a = 2 * 3.14159 * k / 16
                        x, y = px + rad * __import__("math").cos(a), py + rad * __import__("math").sin(a)
                        c.SetCenter(pcbnew.VECTOR2I(mm(x), mm(y)))
                        c.SetEnd(pcbnew.VECTOR2I(mm(x + 0.15), mm(y)))
                        b = _bb(c)
                        if (fr.box[0] < b[0] and b[2] < fr.box[2] and fr.box[1] < b[1] and b[3] < fr.box[3]
                                and not any(_ov(b, pb, 0.16) for _, pb in pads)
                                and not any(_ov(b, o, 0.16) for r2, o in others if r2 != ref)
                                and not (strict and any(fl == fp.IsFlipped() and r2 != ref and _ov(b, cb, 0.16)
                                                        for r2, (fl, cb, rb) in crt.items()))):
                            ok = True
                            break
                    if ok:
                        break
                if ok:
                    break
            if ok:
                fp.Add(c)
                fr.obs.append(_bb(c))
                others.append(('dot', _bb(c)))
            else:
                print(f"silk: no room for a pin-1 dot on {ref}")


def board_labels(board, fps):
    """(text, x, y, layer, height, angle) for the board-level silk."""
    out = [
        ("OpenSFP-USB rev A", 60.0, H - 2.4, pcbnew.B_SilkS, 1.5, 0),
        (f"CERN-OHL-S-2.0  {date.today().isoformat()}  {git_hash()}", 40.0, H - 0.9, pcbnew.B_SilkS, 0.8, 0),
        ("SFP+", 8.0, 15.2, pcbnew.B_SilkS, 1.2, 0),
        ("USB-C", W - 4.4, 18.2, pcbnew.F_SilkS, 1.0, 0),
    ]
    return out
