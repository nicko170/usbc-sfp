"""Mechanical correctness of the edge connectors, checked against the manufacturer drawings (not against
the layout scripts):

  USB-C J401  Molex 105450-0101, SD-105450-001 rev A4 sheet 2 "recommended PCB layout (top view)":
              PCB edge = datum Y; rear shell slots (7.13) behind the edge, slot rows 5.36 apart, slot
              columns 8.64 apart; product profile (0.18) beyond the edge.  Sheet 1: top mount, 3.24 high,
              tongue centre 1.58 above the PCB, shell tails L = 0.80.
  SFP   J501  Molex 74441-0010, SD-74441-001 rev AC2 sheet 3: pegs d1.55 0.90 behind datum A, 9.60 apart;
              pins 1-10 3.20 in front of A, pins 11-20 5.00 behind; 0.80 pitch.
  Cage  J502  TE 2007194-1 host layout = INF-8074i fig 4A/4B (same as TE 2007198 sheet 3): PCB edge = datum
              X; datum A (d0.85) 34.5 from X; d1.05 holes 4.5/14.5/24.5 and 9.5/19.5/29.5/39.5 from X on rows
              14.25 apart; d0.95 holes A-7.2 / A+-2.5 and the rear row A+7.1 (41.6 from X).
              INF-8074i table 4: K 16.5 / AA 11.5 front-of-cage to first solder leg -> cage front 7.0
              beyond the PCB edge; X max 9.8 high.  INF-8074i fig 5 / TE: bezel 3.5 +-0.3 in front of the edge.
"""
import math
import re

import pytest

from conftest import HW, PCB

pcbnew = pytest.importorskip("pcbnew")
import gen_models as gm  # noqa: E402
import parts as P  # noqa: E402

PRETTY = HW / "lib" / (P.LIB + ".pretty")
EDGE_CLEARANCE = 0.30      # opensfp_rev2.kicad_dru "JLC copper to board edge" (JLC minimum 0.2)
TOL = 0.011                # footprint coordinates are rounded to 0.01 / 0.005
GEN = {"J401": ("usbc", P.FP_USBC), "J501": ("sfp", P.FP_SFP), "J502": ("cage", P.FP_CAGE)}


def mm(v):
    return pcbnew.ToMM(v)


@pytest.fixture(scope="module")
def board():
    if not PCB.exists():
        pytest.skip("board not built")
    return pcbnew.LoadBoard(str(PCB))


@pytest.fixture(scope="module")
def outline(board):
    ps = pcbnew.SHAPE_POLY_SET()
    assert board.GetBoardPolygonOutlines(ps)
    assert ps.OutlineCount() == 1
    return ps


def _edge_dist(outline, x, y):
    """signed distance (mm, internal units in) from a point to Edge.Cuts: > 0 inside"""
    p = pcbnew.VECTOR2I(int(x), int(y))
    d = mm(outline.Outline(0).Distance(p, True))
    return d if outline.Contains(p) else -d


def _lib_fp(name):
    return pcbnew.FootprintLoad(str(PRETTY), name)


def _holes(fp):
    """[(x, y, x2, y2, width, plated)] hole segments in footprint mm (footprint at 0,0 rot 0)"""
    out = []
    for pad in fp.Pads():
        if not pad.HasHole():
            continue
        s = pad.GetEffectiveHoleShape()
        a, b = s.GetSeg().A, s.GetSeg().B
        out.append((mm(a.x), mm(a.y), mm(b.x), mm(b.y), mm(s.GetWidth()),
                    pad.GetAttribute() != pcbnew.PAD_ATTRIB_NPTH))
    return out


def _seg_dist(px, py, x1, y1, x2, y2):
    dx, dy = x2 - x1, y2 - y1
    t = 0.0 if dx == dy == 0 else max(0.0, min(1.0, ((px - x1) * dx + (py - y1) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - x1 - t * dx, py - y1 - t * dy)


def _to_board(fp, x, y):
    """footprint-local mm -> board mm (origin at the board's top-left corner)"""
    import pcbgeom
    a = math.radians(fp.GetOrientationDegrees())
    px, py = pcbgeom.to_board(fp.GetPosition())
    return px + x * math.cos(a) + y * math.sin(a), py - x * math.sin(a) + y * math.cos(a)


# ------------------------------------------------------------------------------------------- board edge
def test_every_hole_and_tht_pad_inside_the_outline(board, outline):
    """Every drilled pad of every footprint (PTH, NPTH, slots, mounting holes): hole wall and pad copper
    are inside Edge.Cuts by at least the copper-to-edge clearance."""
    bad, n = [], 0
    for fp in board.GetFootprints():
        for pad in fp.Pads():
            if not pad.HasHole():
                continue
            n += 1
            s = pad.GetEffectiveHoleShape()
            for q in (s.GetSeg().A, s.GetSeg().B):
                d = _edge_dist(outline, q.x, q.y) - mm(s.GetWidth()) / 2
                if d < EDGE_CLEARANCE:
                    bad.append((fp.GetReference(), pad.GetNumber(), "hole", round(d, 3)))
            if pad.GetAttribute() == pcbnew.PAD_ATTRIB_NPTH:
                continue
            poly = pad.GetEffectivePolygon(pcbnew.F_Cu, pcbnew.ERROR_OUTSIDE)
            o = poly.Outline(0)
            d = min(_edge_dist(outline, o.CPoint(i).x, o.CPoint(i).y) for i in range(o.PointCount()))
            if d < EDGE_CLEARANCE - 0.001:
                bad.append((fp.GetReference(), pad.GetNumber(), "copper", round(d, 3)))
    assert n >= 20 + 4 + 2, n          # cage tails, USB-C shell slots, SFP pegs at least
    assert not bad, bad


# ------------------------------------------------------------------------------------------- drawings
def test_usbc_footprint_datums_sd_105450_001():
    fp = _lib_fp(P.FP_USBC)
    edge = [g for g in fp.GraphicalItems() if g.GetLayer() == pcbnew.Dwgs_User and g.Type() == pcbnew.PCB_SHAPE_T]
    assert len(edge) == 1
    ey = mm(edge[0].GetStart().y)
    assert mm(edge[0].GetEnd().y) == pytest.approx(ey)
    assert ey == pytest.approx(gm.USBC_EDGE_Y, abs=1e-6)
    slots = sorted((round((h[0] + h[2]) / 2, 3), round((h[1] + h[3]) / 2, 3), round(h[4], 3),
                    round(abs(h[3] - h[1]) + h[4], 3)) for h in _holes(fp))
    assert len(slots) == 4
    xs = sorted({s[0] for s in slots})
    ys = sorted({s[1] for s in slots})
    assert xs[1] - xs[0] == pytest.approx(8.64, abs=TOL)            # slot columns 8.64
    assert ys[1] - ys[0] == pytest.approx(5.36, abs=TOL)            # slot rows 5.36 +-0.05
    assert ey - ys[0] == pytest.approx(7.13, abs=TOL)               # rear slots (7.13) behind the PCB edge
    assert {s[2] for s in slots} == {0.6}                           # slot width 0.60 +-0.05 (4X)
    assert {s[1:] for s in slots} == {(ys[0], 0.6, 1.6), (ys[1], 0.6, 2.1)}   # 1.60 rear / 2.10 front
    pads = {p.GetNumber(): p for p in fp.Pads() if not p.HasHole()}
    assert len(pads) == 24
    a = [mm(pads[f"A{i}"].GetPosition().x) for i in range(1, 13)]
    assert a[0] == pytest.approx(-3.0) and a[-1] == pytest.approx(3.0)          # A1..A12 over 6.00
    assert mm(pads["A6"].GetPosition().x) == pytest.approx(-0.5) and mm(pads["A7"].GetPosition().x) == pytest.approx(0.5)
    b = [mm(pads[f"B{i}"].GetPosition().x) for i in range(1, 13)]
    assert b == sorted(b, reverse=True)                              # B row runs the other way (B1 next to A12)
    assert b[1] == pytest.approx(2.25) and b[10] == pytest.approx(-2.25)        # B2..B11 over 4.50
    ya, yb = mm(pads["A1"].GetPosition().y), mm(pads["B1"].GetPosition().y)
    assert ya < yb < ys[1] < ey                                      # A row at the rear, mouth at the edge
    # fab outline = product profile: 0.18 beyond the PCB edge
    fab_y = max(mm(g.GetEnd().y) for g in fp.GraphicalItems() if g.GetLayer() == pcbnew.F_Fab and g.Type() == pcbnew.PCB_SHAPE_T)
    assert fab_y - ey == pytest.approx(gm.USBC_OVERHANG, abs=TOL)


def test_sfp_footprint_datums_inf8074_te_molex():
    cage, conn = _lib_fp(P.FP_CAGE), _lib_fp(P.FP_SFP)
    X = gm.CAGE_X_DATUM
    line = [g for g in cage.GraphicalItems() if g.GetLayer() == pcbnew.Dwgs_User and g.Type() == pcbnew.PCB_SHAPE_T]
    assert len(line) == 1 and mm(line[0].GetStart().x) == pytest.approx(X) == mm(line[0].GetEnd().x)
    holes = [(round(h[0] - X, 3), round(h[1], 3), round(h[4], 2)) for h in _holes(cage)]
    assert all(h[5] for h in _holes(cage)) and len(holes) == 20
    top, bot = -7.125, 7.125                                         # rows 14.25 apart about the centreline
    want = {(4.5, top, 1.05), (14.5, top, 1.05), (24.5, top, 1.05),              # datum B, 10.00 x 3
            (9.5, bot, 1.05), (19.5, bot, 1.05), (29.5, bot, 1.05), (39.5, bot, 1.05),
            (24.5, top + 5.675, 1.05), (4.5, top + 8.575, 1.05), (24.5, top + 11.075, 1.05),   # 5.68/8.58/11.08
            (34.5, top, 0.85),                                                   # datum A
            (27.3, top, 0.95), (32.0, top, 0.95), (37.0, top, 0.95),             # A-7.2, A-2.5, A+2.5
            (27.3, bot, 0.95), (32.0, bot, 0.95), (37.0, bot, 0.95),
            (41.6, top + 2.325, 0.95), (41.6, 0.0, 0.95), (41.6, top + 11.925, 0.95)}   # A+7.1, 4.8 pitch
    assert set(holes) == {(round(a, 3), round(b, 3), c) for a, b, c in want}
    assert min(h[0] for h in holes) == 4.5                           # nearest tail is 4.5 mm inside the edge
    # host connector, same origin: pins 1-10 A-3.2 (bezel side), 11-20 A+5.0, pegs A+0.9, 0.8 pitch
    pads = {p.GetNumber(): (mm(p.GetPosition().x) - X, mm(p.GetPosition().y)) for p in conn.Pads() if not p.HasHole()}
    assert len(pads) == 20
    for n in range(1, 11):
        assert pads[str(n)] == pytest.approx((34.5 - 3.2, top + 3.725 + 0.8 * (n - 1)), abs=TOL)
    for n in range(11, 21):
        assert pads[str(n)] == pytest.approx((34.5 + 5.0, top + 3.325 + 0.8 * (20 - n)), abs=TOL)
    pegs = sorted((round(h[0] - X, 3), round(h[1], 3), h[4], h[5]) for h in _holes(conn))
    assert pegs == [(35.4, -4.8, 1.55, False), (35.4, 4.8, 1.55, False)]


def test_connector_to_edge_datums_on_the_board(board, outline):
    import pcbgeom
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    j401, j501, j502 = fps["J401"], fps["J501"], fps["J502"]
    # USB-C: the footprint's PCB-edge line (datum Y) lies on the board edge x = W, mouth pointing out
    x, _ = _to_board(j401, 0.0, gm.USBC_EDGE_Y)
    assert x == pytest.approx(pcbgeom.W, abs=0.01)
    assert _to_board(j401, 0.0, gm.USBC_EDGE_Y + 1)[0] > x
    rear_slot = _to_board(j401, 4.32, -2.805)[0]
    assert pcbgeom.W - rear_slot == pytest.approx(7.13, abs=0.01)   # SD-105450-001 (7.13)
    # cage: datum X on the board edge x = 0, cage axis along +x, cage and connector share the origin
    assert _to_board(j502, gm.CAGE_X_DATUM, 0.0)[0] == pytest.approx(0.0, abs=0.01)
    assert j502.GetOrientationDegrees() == 0 and j501.GetOrientationDegrees() == 0
    assert j501.GetPosition() == j502.GetPosition()
    assert _to_board(j502, gm.CAGE_X_DATUM + 34.5, -7.125)[0] == pytest.approx(34.5, abs=0.01)   # datum A
    assert all(f.GetLayer() == pcbnew.F_Cu for f in (j401, j501, j502))


# ------------------------------------------------------------------------------------------- 3D models
def _model_entries(fp):
    return [(m.m_Filename, (m.m_Offset.x, m.m_Offset.y, m.m_Offset.z), (m.m_Rotation.x, m.m_Rotation.y, m.m_Rotation.z),
             (m.m_Scale.x, m.m_Scale.y, m.m_Scale.z)) for m in fp.Models()]


def _resolve(path):
    path = path.replace("${KIPRJMOD}", str(HW)).replace("${KICAD9_3DMODEL_DIR}", "/usr/share/kicad/3dmodels")
    from pathlib import Path
    return Path(path)


_PT = re.compile(r"CARTESIAN_POINT\s*\(\s*'[^']*'\s*,\s*\(\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*,\s*([-+0-9.eE]+)\s*\)")


def _step_bbox(path):
    pts = [tuple(map(float, m.groups())) for m in _PT.finditer(path.read_text(errors="replace"))]
    return tuple(min(p[i] for p in pts) for i in range(3)), tuple(max(p[i] for p in pts) for i in range(3))


@pytest.mark.parametrize("ref", sorted(GEN))
def test_generated_model_sits_on_the_board_and_tails_hit_the_holes(ref):
    key, fpname = GEN[ref]
    fp, model = _lib_fp(fpname), gm.MODELS[key]()
    (fn, off, rot, scale), = _model_entries(fp)
    assert off == (0, 0, 0) and rot == (0, 0, 0) and scale == (1, 1, 1)
    path = _resolve(fn)
    assert path.name == model.name + ".step" and path.exists()
    # the file on disk is the generator's output (model y = -footprint y)
    (lo, hi), (blo, bhi) = _step_bbox(path), model.bbox()          # (the STEP also holds the origin point)
    assert lo == pytest.approx((min(blo[0], 0), min(-bhi[1], 0), blo[2]), abs=1e-4)
    assert hi == pytest.approx((max(bhi[0], 0), max(-blo[1], 0), bhi[2]), abs=1e-4)
    # mounting plane: bodies start exactly on the board top, nothing but tails below it
    (_, _, z0), (_, _, z1) = model.bbox("body")
    assert z0 == 0.0 and z1 > 3.0
    for kind, _, pts, _ in model.solids:
        zs = [p[2] for p in pts]
        assert (min(zs) >= 0.0) if kind == "body" else (max(zs) == 0.0 and min(zs) < 0.0), (kind, zs)
    # every tail goes into exactly one hole of the footprint, every hole gets exactly one tail
    holes = _holes(fp)
    used = []
    for pts in model.tail_outlines():
        hit = [i for i, h in enumerate(holes) if all(_seg_dist(x, y, *h[:4]) <= h[4] / 2 + 1e-6 for x, y in pts)]
        assert len(hit) == 1, (ref, "tail misses the holes", pts)
        used.append(hit[0])
    assert sorted(used) == list(range(len(holes))), (ref, "holes without a tail / shared holes")
    assert len(holes) == {"usbc": 4, "sfp": 2, "cage": 20}[key]


def test_generated_model_dimensions_match_the_drawings():
    u, s, c = gm.MODELS["usbc"](), gm.MODELS["sfp"](), gm.MODELS["cage"]()
    (x0, y0, _), (x1, y1, z1) = u.bbox("body")
    assert x1 - x0 == pytest.approx(8.94) and z1 == pytest.approx(3.24)          # SD-105450-001 sheet 1
    assert y1 == pytest.approx(4.325 + 0.18)                                      # mouth 0.18 beyond the PCB edge
    assert min(t[4] for t in u.tails()) == pytest.approx(-0.80)                   # L (-0101)
    (x0, y0, _), (x1, y1, z1) = s.bbox("body")
    assert z1 == pytest.approx(5.38) and y1 - y0 == pytest.approx(11.0)           # SD-74441-001 sheet 2
    assert min(t[4] for t in s.tails()) == pytest.approx(-1.10)                   # dimension A, 74441-0010
    (x0, y0, _), (x1, y1, z1) = c.bbox("body")
    assert gm.CAGE_X_DATUM - x0 == pytest.approx(7.0)                             # INF-8074i K 16.5 - 9.5
    assert x1 - x0 <= 48.8 and z1 <= 9.8 + 0.31                                   # A max, X max (+ EMI springs)
    assert y1 - y0 <= 15.0 + 0.61                                                 # AC max (+ EMI springs)
    assert min(t[4] for t in c.tails()) == pytest.approx(-2.8)                    # TE 2007194 tail length


def test_models_on_the_board(board, outline):
    """Board frame: tails inside the outline, USB-C mouth 0.18 beyond the east edge, cage front 7.0 beyond the
    west edge (bezel side), the host connector inside the cage, nothing else overhanging."""
    import pcbgeom
    fps = {f.GetReference(): f for f in board.GetFootprints()}
    box = {}
    for ref, (key, _) in GEN.items():
        fp, model = fps[ref], gm.MODELS[key]()
        (fn, off, rot, scale), = _model_entries(fp)
        assert _resolve(fn).name == model.name + ".step" and off == (0, 0, 0) and rot == (0, 0, 0), ref
        for x0, x1, y0, y1, z0, _ in model.tails():
            for x in (x0, x1):
                for y in (y0, y1):
                    bx, by = _to_board(fp, x, y)
                    d = _edge_dist(outline, pcbnew.FromMM(bx + pcbgeom.ORIGIN[0]), pcbnew.FromMM(by + pcbgeom.ORIGIN[1]))
                    assert d > EDGE_CLEARANCE, (ref, "tail outside the board", round(bx, 2), round(by, 2))
        (x0, y0, _), (x1, y1, _) = model.bbox("body")
        c = [_to_board(fp, x, y) for x in (x0, x1) for y in (y0, y1)]
        box[ref] = (min(p[0] for p in c), min(p[1] for p in c), max(p[0] for p in c), max(p[1] for p in c))
    W, H = pcbgeom.W, pcbgeom.H
    u, s, c = box["J401"], box["J501"], box["J502"]
    assert u[2] == pytest.approx(W + 0.18, abs=0.01) and u[0] > 0 and 0 < u[1] < u[3] < H     # SD-105450-001 (0.18)
    assert c[0] == pytest.approx(-7.0, abs=0.01) and c[2] < W and 0 < c[1] < c[3] < H          # INF-8074i K/AA
    assert c[0] + 0.25 < s[0] and s[2] < c[2] - 0.25 and c[1] + 0.25 < s[1] and s[3] < c[3] - 0.25
    assert s[0] > 0
    th = mm(board.GetDesignSettings().GetBoardThickness())
    assert gm.CAGE_TAIL_L > th > gm.SFP_PEG_L and th > gm.USBC_TAIL_L        # cage tails come through for soldering


def test_no_3d_model_below_the_board_surface(board):
    """All footprints: the model (with its footprint offset) starts on the mounting plane -- not below the
    board surface (the EasyEDA oscillator STEP rendered inside the board, the BGA balls 0.2 mm into it) and
    not floating -- except for footprints with holes (through-hole tails / pegs go below)."""
    cache, bad, seen = {}, [], 0
    for fp in board.GetFootprints():
        has_hole = any(p.HasHole() for p in fp.Pads())
        for fn, off, rot, scale in _model_entries(fp):
            path = _resolve(fn)
            if path.suffix.lower() == ".wrl" and path.with_suffix(".step").exists():
                path = path.with_suffix(".step")
            assert path.exists(), (fp.GetReference(), fn)
            if path.suffix.lower() not in (".step", ".stp"):
                bad.append((fp.GetReference(), "model without STEP geometry", path.name))
                continue
            if path not in cache:
                cache[path] = _step_bbox(path)
            (_, _, z0), (_, _, z1) = cache[path]
            seen += 1
            if rot[0] or rot[1]:
                bad.append((fp.GetReference(), "model tilted", rot))
            zmin = z0 * scale[2] + off[2]
            if (not has_hole and not -0.05 <= zmin <= 0.15) or z1 * scale[2] + off[2] <= 0.1:
                bad.append((fp.GetReference(), path.name, "zmin", round(zmin, 3), "offset z", off[2]))
    assert seen > 200
    assert not bad, bad[:20]
