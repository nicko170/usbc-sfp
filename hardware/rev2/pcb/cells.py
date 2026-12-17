"""Placement cells (MIT): a regulator and its passives as one rigid group, laid out once per the vendor's
layout example and stamped per instance (pcb/placement.yaml `cells:`), so every converter on the board
has the same, reviewable geometry.

A template maps role -> (x, y, rot) in cell-local mm with the IC at the origin, rotation 0 (KiCad sense:
positive = counter-clockwise on screen, y down). An instance gives the IC position, the cell rotation
(multiples of 90) and role -> reference; roles a regulator does not have are simply left out.

BUCK  TI TLV62569 (DDC-6: 1 EN, 2 GND, 3 SW, 4 VIN, 5 PG, 6 FB), datasheet SLVSDG5 section 10 "Layout":
      input capacitor directly at VIN/GND (its GND returns under the body to pin 2), inductor at SW with
      the shortest possible switch node, output capacitors behind the inductor, feedback divider at the
      FB pin on the side away from SW and the inductor, sense taken behind the output capacitors.
LDO   SOT-23-5 (TLV758P / TPS7A20: 1 IN, 2 GND, 3 EN, 4 FB or NC, 5 OUT): input and output capacitors
      at the pins with a common ground, divider at FB, the 0R rail link (and its 1k bring-up bridge) on
      the output side.
"""
from pcbgeom import rot

BUCK = {
    "U":    (0.0, 0.0, 0),
    "L":    (-4.75, 0.95, 180),     # pad 1 (SW) 0.8 mm from pin 3
    "CIN":  (0.9, 2.6, 180),        # pad 1 (VIN) under pin 4, pad 2 (GND) on the under-body ground spine
    "CO1":  (-8.0, 0.0, 270),       # pad 1 (Vout) north, pad 2 (GND) south
    "CO2":  (-9.6, 0.0, 270),
    "C100": (-9.6, 0.0, 270),       # 100 nF; takes the CO2 slot when there is one bulk capacitor
    "LINK": (-11.2, 0.0, 270),      # 0R rail link: pad 1 (Vout) north, pad 2 (rail) south
    "RT":   (3.45, -2.05, 180),     # divider top: pad 2 (FB) toward the IC
    "RB":   (3.45, -0.95, 0),       # divider bottom: pad 1 (FB) at pin 6
    "REN":  (-1.0, -2.45, 0),       # EN pull-down above pin 1
}
BUCK2 = dict(BUCK, C100=(-10.95, 0.0, 270), LINK=(-12.7, 0.0, 270), BRG=(-14.3, 0.0, 270))   # two bulk caps

LDO = {
    "U":    (0.0, 0.0, 0),
    "CIN":  (-1.3, -2.3, 0),        # pad 1 (IN) west, pad 2 (GND) at the cell centre line
    "COUT": (1.3, -2.3, 180),       # pad 1 (OUT) east, GND shared with CIN
    "LINK": (3.2, -1.6, 90),        # pad 1 (OUT) south at pin 5, pad 2 (rail) north
    "BRG":  (3.2, 1.1, 270),        # 1k bridge across the link: pad 1 (OUT) north
    "RT":   (-0.9, 2.3, 0),         # pad 1 (rail sense), pad 2 (FB)
    "RB":   (1.2, 2.3, 0),          # pad 1 (FB), pad 2 (GND)
}
TEMPLATES = {"buck": BUCK, "buck2": BUCK2, "ldo": LDO}


def expand(cell):
    """{type, at: [x, y], rot, refs: {role: ref}} -> {ref: (x, y, rot, 'F')}"""
    t = TEMPLATES[cell["type"]]
    cx, cy = cell["at"]
    cr = cell.get("rot", 0)
    out = {}
    for role, ref in cell["refs"].items():
        x, y, r = t[role]
        dx, dy = rot(x, y, cr)
        out[ref] = (round(cx + dx, 4), round(cy + dy, 4), (r + cr) % 360, "F")
    return out


# Cell copper on F.Cu, cell-local like the templates: ("track", width, [points]) joins pads directly (switch
# node, feedback, input), ("zone", anchor, [polygon]) is a filled shape on the net of the pad under `anchor`
# (regulator output: inductor / output capacitors / rail link). The net of a track is that of the pad under
# its first point, so the same template serves every instance.
BUCK_CU = [
    ("track", 0.6, [(-1.35, 0.95), (-3.25, 0.95)]),                       # SW: pin 3 -> inductor, 0.8 mm gap
    ("track", 0.2, [(1.35, -0.95), (2.94, -0.95), (2.94, -2.05)]),        # FB: pin 6 -> RB.1 -> RT.2
    ("zone", (1.35, 0.95), [(0.82, 0.67), (2.13, 0.67), (2.13, 3.06), (1.25, 3.06), (1.25, 1.23), (0.82, 1.23)]),  # VIN
    ("zone", (-6.25, 0.0), [(-11.75, -1.3), (-5.7, -1.3), (-5.7, -0.28), (-11.75, -0.28)]),   # Vout bar
]
BUCK2_CU = BUCK_CU[:3] + [("zone", (-6.25, 0.0), [(-14.75, -1.3), (-5.7, -1.3), (-5.7, -0.28), (-14.75, -0.28)])]
LDO_CU = [
    ("track", 0.4, [(-1.14, -0.95), (-1.14, -1.66), (-1.78, -2.3)]),      # IN: pin 1 -> CIN
    ("zone", (1.14, -0.95), [(0.5, -0.62), (0.5, -1.27), (1.5, -1.27), (1.5, -2.62), (2.07, -2.62), (2.07, -1.27),
                             (3.68, -1.27), (3.68, 0.92), (2.72, 0.92), (2.72, -0.62)]),      # OUT
    ("track", 0.2, [(-0.39, 2.3), (0.69, 2.3), (0.69, 1.4), (1.14, 0.95)]),                  # FB divider -> pin 4
]
COPPER = {"buck": BUCK_CU, "buck2": BUCK2_CU, "ldo": LDO_CU}


def copper(cell):
    """board-mm copper of one cell instance: [("track", width, pts) | ("zone", anchor, poly)]"""
    cx, cy = cell["at"]
    cr = cell.get("rot", 0)

    def tb(p):
        dx, dy = rot(p[0], p[1], cr)
        return (round(cx + dx, 4), round(cy + dy, 4))
    out = []
    for kind, a, pts in COPPER[cell["type"]]:
        if kind == "track" and cell["type"] == "ldo" and len(pts) == 4 and "RT" not in cell["refs"]:
            continue                                     # fixed-output LDO: no divider
        out.append((kind, a if kind == "track" else tb(a), [tb(p) for p in pts]))
    return out


def pad_net_at(board, x, y, layer="F.Cu"):
    import pcbnew
    from pcbgeom import LAYER, pt
    p = pt(x, y)
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if pad.IsOnLayer(LAYER[layer]) and pad.HitTest(p):
                return pad.GetNetname()
    raise KeyError(f"no pad at ({x}, {y}) on {layer}")


def lay_tracks(board, placement_yaml):
    """the cells' pad-to-pad tracks (locked); their filled shapes are zones (pcb/zones.py)"""
    from pcbgeom import track
    n = 0
    for cell in placement_yaml.get("cells") or []:
        for kind, w, pts in copper(cell):
            if kind == "track":
                track(board, pad_net_at(board, *pts[0]), "F.Cu", pts, w, locked=True)
                n += 1
    return n
