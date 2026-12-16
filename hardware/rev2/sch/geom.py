"""Schematic geometry shared by the drawing engine (canvas.py) and the layout checker (sheetgeom.py) (MIT).

Coordinates: library symbols are y-up, the schematic is y-down (mm). A placed symbol at (ox, oy)
rotated `rot` degrees (counter-clockwise on screen) maps a library point (px, py) to
(ox + px*c - py*s, oy - (px*s + py*c)).
Text extents follow KiCad's stroke font as measured from a kicad-cli SVG export: an upper-case
glyph advances ~0.86 x the font size, cap height = font size.
"""
import math
import re

GRID = 1.27          # 50 mil
CHAR_W = 0.86        # advance / font size (KiCad newstroke, upper case, measured)

PAPER = {"A4": (297.0, 210.0), "A3": (420.0, 297.0), "A2": (594.0, 420.0), "A1": (841.0, 594.0)}
FRAME_MARGIN = 12.0                       # KiCad default page layout: inner border
TITLE_BLOCK = (108.0, 32.0)               # w, h, anchored at the inner border's bottom-right corner


def snap(v, g=GRID):
    return round(round(v / g) * g, 4)


def on_grid(v, g=GRID):
    return abs(v / g - round(v / g)) < 1e-3


def rot_pt(px, py, rot):
    c, s = round(math.cos(math.radians(rot))), round(math.sin(math.radians(rot)))
    return px * c - py * s, px * s + py * c


def to_sch(ox, oy, rot, px, py, mirror=False):
    """mirror=True: KiCad (mirror y), i.e. left-right flip of the library drawing (rot 0 only)."""
    if mirror:
        px = -px
    rx, ry = rot_pt(px, py, rot)
    return round(ox + rx, 4), round(oy - ry, 4)


def dir_vec(angle):
    """Unit vector on the schematic (y down) for a y-up angle in degrees."""
    a = math.radians(angle % 360)
    return round(math.cos(a)), -round(math.sin(a))


def plain(text):
    """Text as drawn: KiCad markup ~{..} _{..} ^{..} reduced to its characters."""
    return re.sub(r"[~_^]\{([^}]*)\}", r"\1", text)


def text_w(text, size=1.27):
    lines = plain(text).split("\n")
    return max(len(l) for l in lines) * CHAR_W * size


def text_box(text, x, y, size=1.27, hj="center", vj="center", angle=0):
    """Axis-aligned box of a text item anchored at (x, y)."""
    n = plain(text).count("\n") + 1
    w, h = text_w(text, size), size * (1 + 1.6 * (n - 1))
    x0 = {"left": 0, "center": -w / 2, "right": -w}[hj]
    y0 = {"top": 0, "center": -h / 2, "bottom": -h}[vj]
    if angle % 180 == 0:
        return (x + x0, y + y0, x + x0 + w, y + y0 + h)
    # vertical text reads bottom-to-top: the run along -y
    return (x + y0, y - x0 - w, x + y0 + h, y - x0)


def lib_graphics_box(sym_node, unit, kids, kid):
    """Bounding box (y-up library coords) of the body graphics of one unit (units 0 + unit, style 0/1)."""
    xs, ys = [], []
    base = str(sym_node[1]).split(":")[-1]
    for sub in kids(sym_node, "symbol"):
        name = str(sub[1])
        tail = name[len(base) + 1:] if name.startswith(base + "_") else "0_1"
        try:
            u, st = (int(t) for t in tail.split("_"))
        except ValueError:
            continue
        if u not in (0, unit) or st not in (0, 1):
            continue
        for g in sub:
            if not isinstance(g, list):
                continue
            if g[0] == "rectangle":
                for k in ("start", "end"):
                    p = kid(g, k)
                    xs.append(float(p[1])), ys.append(float(p[2]))
            elif g[0] in ("polyline", "bezier"):
                for p in kids(kid(g, "pts"), "xy"):
                    xs.append(float(p[1])), ys.append(float(p[2]))
            elif g[0] == "circle":
                c, r = kid(g, "center"), float(kid(g, "radius")[1])
                xs += [float(c[1]) - r, float(c[1]) + r]
                ys += [float(c[2]) - r, float(c[2]) + r]
            elif g[0] == "arc":
                for k in ("start", "mid", "end"):
                    p = kid(g, k)
                    xs.append(float(p[1])), ys.append(float(p[2]))
    if not xs:
        return None
    return min(xs), min(ys), max(xs), max(ys)


def place_box(box, ox, oy, rot, mirror=False):
    """Library (y-up) box -> schematic (y-down) box for a placed symbol."""
    x0, y0, x1, y1 = box
    pts = [to_sch(ox, oy, rot, x, y, mirror) for x in (x0, x1) for y in (y0, y1)]
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def overlap(a, b, eps=0.05):
    return a[0] < b[2] - eps and b[0] < a[2] - eps and a[1] < b[3] - eps and b[1] < a[3] - eps


def seg_hits_box(seg, box, eps=0.05):
    """Does an orthogonal segment pass through the interior of a box?"""
    (x1, y1), (x2, y2) = seg
    bx0, by0, bx1, by1 = box[0] + eps, box[1] + eps, box[2] - eps, box[3] - eps
    if bx0 >= bx1 or by0 >= by1:
        return False
    if abs(y1 - y2) < 1e-6:
        return by0 < y1 < by1 and min(x1, x2) < bx1 and max(x1, x2) > bx0
    return bx0 < x1 < bx1 and min(y1, y2) < by1 and max(y1, y2) > by0


def frame(paper):
    w, h = PAPER[paper]
    m = FRAME_MARGIN
    tb = (w - m - TITLE_BLOCK[0], h - m - TITLE_BLOCK[1], w - m, h - m)
    return (m, m, w - m, h - m), tb


def label_box(kind, text, x, y, angle, size=1.27):
    """Local label: text above the wire end; global label: outlined flag around the text."""
    w = text_w(text, size)
    if kind == "label":
        L, H = w + 0.6, size + 0.6
        off = 0.25
        if angle == 0:
            return (x, y - H - off, x + L, y - off)
        if angle == 180:
            return (x - L, y - H - off, x, y - off)
        if angle == 90:
            return (x - H - off, y - L, x - off, y)
        return (x - H - off, y, x - off, y + L)
    L, H = w + 2.2 * size, 1.9 * size
    if angle == 0:
        return (x, y - H / 2, x + L, y + H / 2)
    if angle == 180:
        return (x - L, y - H / 2, x, y + H / 2)
    if angle == 90:
        return (x - H / 2, y - L, x + H / 2, y)
    return (x - H / 2, y, x + H / 2, y + L)
