#!/usr/bin/env python3
"""Zoomed per-layer review pictures of the FPGA ball field, coloured by net (MIT).

  render_u1.py [BOARD] [OUTDIR] [prefix] [x0 y0 x1 y1] [layers]

Filled zones, tracks, vias (pad + hole) and the ball positions with their nets: what the planes look like between
the 0.5 mm-pitch vias (review/u1_In1.Cu.png ... u1_In4.Cu.png; pre-order audit S1, 2026-12-17). Default: the
project board into hardware/rev2/review/."""
import hashlib
import sys
from pathlib import Path
import pcbnew
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Circle, PathPatch
from matplotlib.path import Path as MPath

OX, OY = 100.0, 100.0
FIXED = {"GND": "#3a3f47", "0V9_CORE": "#e53935", "0V9_AQ": "#fb8c00", "0V9_TQ": "#fdd835", "3V3": "#1e88e5",
         "1V8": "#43a047", "3V3_VCCIO": "#00acc1", "3V3_VCCX": "#8e24aa", "1V8_SDS": "#7cb342", "VEFUSE": "#d81b60",
         "0V9_VDDAM": "#ff7043", "1V8_VDDXM": "#26a69a", "1V2_VDD12M": "#5c6bc0", "3V3_AON": "#6d4c41", "VBUS_C": "#c0ca33"}


def colour(net):
    if net in FIXED:
        return FIXED[net]
    h = hashlib.md5(net.encode()).digest()
    return "#%02x%02x%02x" % (120 + h[0] % 120, 120 + h[1] % 120, 120 + h[2] % 120)


def bxy(v):
    return pcbnew.ToMM(v.x) - OX, pcbnew.ToMM(v.y) - OY


def poly_path(ps, i):
    verts, codes = [], []
    rings = [ps.Outline(i)] + [ps.Hole(i, h) for h in range(ps.HoleCount(i))]
    for ring in rings:
        n = ring.PointCount()
        pts = [bxy(ring.CPoint(k)) for k in range(n)]
        verts += pts + [pts[0]]
        codes += [MPath.MOVETO] + [MPath.LINETO] * (n - 1) + [MPath.CLOSEPOLY]
    return MPath(verts, codes)


def render(board, layer, out, win, title=""):
    x0, y0, x1, y1 = win
    lid = board.GetLayerID(layer)
    fig, ax = plt.subplots(figsize=(16, 16 * (y1 - y0) / (x1 - x0)), dpi=125)
    ax.set_facecolor("#0b0b0b")
    inwin = lambda x, y, m=1.0: x0 - m <= x <= x1 + m and y0 - m <= y <= y1 + m
    for z in board.Zones():
        if z.GetIsRuleArea() or not z.IsOnLayer(lid):
            continue
        ps = z.GetFilledPolysList(lid)
        for i in range(ps.OutlineCount()):
            bb = ps.Outline(i).BBox()
            a, b = bxy(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop())), bxy(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            if b[0] < x0 or a[0] > x1 or b[1] < y0 or a[1] > y1:
                continue
            ax.add_patch(PathPatch(poly_path(ps, i), fc=colour(z.GetNetname()), ec="none", alpha=0.75, zorder=1))
    scale = 16 * 125 / (x1 - x0)                       # px per mm
    for t in board.GetTracks():
        if t.GetClass() == "PCB_VIA":
            continue
        if t.GetLayer() != lid:
            continue
        a, b = bxy(t.GetStart()), bxy(t.GetEnd())
        if not (inwin(*a) or inwin(*b)):
            continue
        ax.plot([a[0], b[0]], [a[1], b[1]], color=colour(t.GetNetname()), lw=pcbnew.ToMM(t.GetWidth()) * scale * 72 / 125,
                solid_capstyle="round", zorder=3)
    for t in board.GetTracks():
        if t.GetClass() != "PCB_VIA":
            continue
        x, y = bxy(t.GetPosition())
        if not inwin(x, y):
            continue
        ax.add_patch(Circle((x, y), pcbnew.ToMM(t.GetWidth(lid)) / 2, fc=colour(t.GetNetname()), ec="white", lw=0.4, zorder=4))
        ax.add_patch(Circle((x, y), pcbnew.ToMM(t.GetDrillValue()) / 2, fc="black", ec="none", zorder=5))
    for fp in board.GetFootprints():
        for p in fp.Pads():
            x, y = bxy(p.GetPosition())
            if not inwin(x, y):
                continue
            if p.IsOnLayer(lid) and p.IsOnCopperLayer():
                poly = pcbnew.SHAPE_POLY_SET()
                p.TransformShapeToPolygon(poly, lid, 0, 5000, pcbnew.ERROR_INSIDE)
                if poly.OutlineCount():
                    ax.add_patch(PathPatch(poly_path(poly, 0), fc=colour(p.GetNetname() or "nc"), ec="white", lw=0.3,
                                           alpha=0.9, zorder=2))
            if fp.GetReference() == "U1":
                n = p.GetNetname()
                nc = not n or n.startswith("unconnected")
                ax.add_patch(Circle((x, y), 0.125, fc="none", ec="#888888" if nc else "#ffffff", lw=0.3, ls=":", zorder=6))
                ax.text(x, y - 0.17, p.GetNumber() + ("" if nc else " " + n.split("/")[-1][:9]), color="#bbbbbb" if nc else "white",
                        fontsize=3.6, ha="center", va="center", zorder=7)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y1, y0)
    ax.set_aspect("equal")
    ax.set_title(f"{layer}  x {x0:g}..{x1:g}  y {y0:g}..{y1:g} mm  {title}", color="black", fontsize=10)
    ax.tick_params(labelsize=6)
    fig.tight_layout()
    fig.savefig(out)
    plt.close(fig)


if __name__ == "__main__":
    HW = Path(__file__).resolve().parents[1]
    board = pcbnew.LoadBoard(sys.argv[1] if len(sys.argv) > 1 else str(HW / "opensfp_rev2.kicad_pcb"))
    outdir = Path(sys.argv[2] if len(sys.argv) > 2 else HW / "review")
    outdir.mkdir(parents=True, exist_ok=True)
    prefix = sys.argv[3] if len(sys.argv) > 3 else "u1_"
    win = tuple(float(v) for v in sys.argv[4:8]) if len(sys.argv) > 7 else (45.6, 4.4, 56.4, 14.6)
    layers = sys.argv[8].split(",") if len(sys.argv) > 8 else ["F.Cu", "In1.Cu", "In2.Cu", "In3.Cu", "In4.Cu", "B.Cu"]
    for layer in layers:
        render(board, layer, outdir / f"{prefix}{layer}.png", win)
        print(outdir / f"{prefix}{layer}.png")
