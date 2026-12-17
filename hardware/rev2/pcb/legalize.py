#!/usr/bin/env python3
"""Placement legaliser (tool, MIT): take placement.yaml seed positions, keep the anchors where they are,
and move every other part the shortest distance (spiral search) to a spot where its courtyard is inside
the board, clear of other courtyards on its side, clear of plated/NPTH holes on either side, and clear of
the SFP cage courtyard on F.Cu, and outside the F.Cu `reserve:` boxes of placement.yaml (high-speed
corridors, Task 14) unless listed in the box's `allow`. Writes the result back as an explicit `parts:` map, so placement.yaml
stays plain, reviewable data. Run it after editing seeds; the build itself never moves anything.

  legalize.py [--anchor REF ...]
"""
import argparse
import math
import sys
from pathlib import Path

import pcbnew
import yaml

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "pcb"), str(HW / "scripts")]
import netimport  # noqa: E402
import outline  # noqa: E402
import place  # noqa: E402
from pcbgeom import H, W, pt, to_board  # noqa: E402

# never moved: connectors, mechanics, the FPGA and the parts whose position is an electrical decision
ANCHORS = {"J501", "J502", "J401", "H701", "H702", "J601", "J602", "U1", "U601", "U201", "U602", "Y301",
           "Y303", "U402", "U403", "L101", "L102", "L103", "U103", "U104", "U105"}
HOLE_MARGIN = 0.6     # courtyard to plated/NPTH hole pad edge (THT soldering, cage tails)
EDGE = 0.15           # courtyard to board edge


def bbox(fp):
    side = pcbnew.B_CrtYd if fp.IsFlipped() else pcbnew.F_CrtYd
    cy = fp.GetCourtyard(side)
    bb = cy.BBox() if cy.OutlineCount() else fp.GetBoundingBox(False)
    x0, y0 = to_board(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
    x1, y1 = to_board(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
    return [x0, y0, x1, y1]


def overlap(a, b, gap=0.0):
    return a[0] < b[2] + gap and b[0] < a[2] + gap and a[1] < b[3] + gap and b[1] < a[3] + gap


def holes(fps):
    out = []
    for ref, fp in fps.items():
        for p in fp.Pads():
            if p.GetDrillSize().x > 0 and p.GetAttribute() in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
                x, y = to_board(p.GetPosition())
                r = max(pcbnew.ToMM(p.GetSize().x), pcbnew.ToMM(p.GetSize().y)) / 2 + HOLE_MARGIN
                out.append((ref, [x - r, y - r, x + r, y + r]))
    return out


def main(extra_anchors=()):
    anchors = ANCHORS | set(extra_anchors)
    board = pcbnew.NewBoard("/tmp/legalize.kicad_pcb")
    outline.setup(board)
    fps, _ = netimport.populate(board, netimport.export_netlist())
    plc = place.load()
    place.apply(board, fps, plc)
    hl = holes(fps)
    reserves = (yaml.safe_load(Path(place.YAML).read_text()) or {}).get("reserve") or []
    cage_top = bbox(fps["J502"])
    cage_top[0] = 0.0
    placed = {"F": [], "B": []}
    order = sorted(fps, key=lambda r: (r not in anchors, -(lambda b: (b[2] - b[0]) * (b[3] - b[1]))(bbox(fps[r]))))
    result = {}
    moved = []
    for ref in order:
        fp = fps[ref]
        x, y, r, side = plc[ref]
        if ref in anchors:
            placed[side].append((ref, bbox(fp)))
            result[ref] = [x, y, r, side]
            continue
        bb0 = bbox(fp)
        ox, oy = x - (bb0[0] + bb0[2]) / 2, y - (bb0[1] + bb0[3]) / 2   # origin vs courtyard centre
        w, h = bb0[2] - bb0[0], bb0[3] - bb0[1]

        def ok(cx, cy):
            b = [cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2]
            if b[0] < EDGE or b[1] < EDGE or b[2] > W - EDGE or b[3] > H - EDGE:
                return False
            if side == "F" and ref not in ("J501",) and overlap(b, cage_top):
                return False
            if any(overlap(b, o) for _, o in placed[side]):
                return False
            if any(overlap(b, o) for hr, o in hl if hr != ref):
                return False
            if side == "F" and any(overlap(b, rv["box"]) and ref not in (rv.get("allow") or []) for rv in reserves):
                return False
            return True

        cx, cy = (bb0[0] + bb0[2]) / 2, (bb0[1] + bb0[3]) / 2
        best = None
        if ok(cx, cy):
            best = (cx, cy)
        else:
            step = 0.1
            for k in range(1, 120):
                rad = k * step
                n = max(8, int(2 * math.pi * rad / step))
                for i in range(n):
                    a = 2 * math.pi * i / n
                    tx, ty = cx + rad * math.cos(a), cy + rad * math.sin(a)
                    if ok(tx, ty):
                        best = (tx, ty)
                        break
                if best:
                    break
        if best is None:
            print(f"!! no spot for {ref} near ({x:.2f},{y:.2f})")
            best = (cx, cy)
        nx, ny = round(best[0] + ox, 3), round(best[1] + oy, 3)
        if abs(nx - x) > 1e-3 or abs(ny - y) > 1e-3:
            moved.append((ref, round(math.hypot(nx - x, ny - y), 2)))
        fp.SetPosition(pt(nx, ny))
        placed[side].append((ref, bbox(fp)))
        result[ref] = [nx, ny, r, side]
    text = Path(place.YAML).read_text()
    head = text.split("\nparts:")[0]   # keeps the reserve: block (HS corridors) above parts:
    body = {"parts": {k: result[k] for k in sorted(result, key=lambda s: (s.rstrip("0123456789"),
                                                                        int(s[len(s.rstrip('0123456789')):] or 0)))}}
    out = head + "\n" + yaml.safe_dump(body, default_flow_style=None, sort_keys=False, width=200)
    Path(place.YAML).write_text(out)
    print(f"moved {len(moved)}: " + ", ".join(f"{r}+{d}" for r, d in sorted(moved, key=lambda t: -t[1])[:25]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--anchor", nargs="*", default=[])
    main(ap.parse_args().anchor)
