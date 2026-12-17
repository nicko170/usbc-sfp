#!/usr/bin/env python3
"""Generated STEP models for the three edge parts (MIT), built from the manufacturer drawings.

Every model is a list of convex solids in FOOTPRINT coordinates (mm; x right, y down as in the .kicad_mod,
z up from the board top = mounting plane z 0), written as AP214 B-rep with colours, so the same file is
used by kicad-cli render, the STEP / GLB export and the web viewer (footprint model offset 0, rotation 0).
Solids are 'body' (z >= 0, sits on the board) or 'tail' (z <= 0, must go into a hole of the footprint);
tests/test_connector_mech.py checks both against the footprints and the board outline.

USB-C  Molex 105450-0101, SD-105450-001 rev A4 (top mount):
         sheet 2 layout: PCB edge = datum Y, product profile 0.18 beyond it; shell tail slots 8.64 apart,
         5.36 pitch, rear slot (7.13) from the edge  -> footprint y: edge 4.325, mouth 4.505, slots 2.555 / -2.805
         sheet 1: length 7.90, width 8.94, height 3.24 above the PCB, mouth opening 8.34 x 2.56 with its centre
         (tongue, 6.69 x 0.70) 1.58 above the PCB, tongue tip 0.20 behind the mouth (4.50 / 4.70),
         shell tails 0.30 thick, 1.50 (front) / 1.00 (rear) wide, L = 0.80 below the PCB surface (-0101)
SFP    Molex 74441-0010, SD-74441-001 rev AC2:
         sheet 2: body 7.95 deep (+0.28 lip) x 5.38 high, 11.0 wide; pegs d1.40, 9.6 apart, 3.98 behind the
         card-slot face; INF-8074i table 3: slot 9.4 x 1.35, bottom of slot 2.6 above the PCB, 6.0 deep
         sheet 3 layout: pegs 0.90 behind datum A, pins 1-10 3.20 in front of it (slot side), 11-20 5.00 behind
Cage   TE 2007194-1 (solder tail, 2.8 mm tails), layout = INF-8074i fig 4A / TE 2007198 sheet 3:
         PCB edge = datum X; tails 4.5 / 14.5 / 24.5 / 27.3 / 32 / 34.5 / 37 from X on the pin-1 side,
         9.5 / 19.5 / 27.3 / 29.5 / 32 / 37 / 39.5 on the other, rows 14.25 apart; floor tabs and the three
         rear EMI pins (41.6 from X).  INF-8074i table 4: first solder leg 16.5 (K) / 11.5 (AA) behind the
         cage front -> the cage front overhangs the PCB edge by 7.0; length <= 48.8 (A), width 14.5,
         height 9.7 (TE; X max 9.8), floor to 35.0 (AN) behind the front, sheet 0.25.
"""
import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "usbc_sfp.3dshapes")

STEEL, TONGUE, GOLD = (0.80, 0.81, 0.84), (0.12, 0.12, 0.13), (0.85, 0.68, 0.25)
BLACK, DARK, TIN = (0.06, 0.06, 0.06), (0.22, 0.22, 0.24), (0.72, 0.73, 0.75)

# ---- drawing values (footprint frames; the tests cite the same numbers) -----------------------------
USBC_EDGE_Y = 4.325           # PCB edge (datum Y) in the footprint: rear slot centre -2.805 + (7.13)
USBC_OVERHANG = 0.18          # product profile beyond the PCB edge
USBC_LEN, USBC_W, USBC_H = 7.90, 8.94, 3.24
USBC_TAIL_L = 0.80            # dimension L of -0101
SFP_PEG_L = 1.10              # dimension A of 74441-0010 (table, sheet 1)
SFP_H = 5.38
CAGE_X_DATUM = -41.6          # datum X (PCB edge) in the shared SFP footprint frame (rear EMI pins at 0)
CAGE_FRONT_OVERHANG = 7.0     # K 16.5 - 9.5 = AA 11.5 - 4.5
CAGE_H, CAGE_W, CAGE_T = 9.7, 14.5, 0.25
CAGE_TAIL_L = 2.8


class Model:
    def __init__(self, name):
        self.name = name
        self.solids = []          # (kind, rgb, pts[(x, y, z)], faces[(i, ...)])

    def add(self, pts, faces, rgb, kind="body"):
        self.solids.append((kind, rgb, [tuple(map(float, p)) for p in pts], [tuple(f) for f in faces]))

    def box(self, x0, x1, y0, y1, z0, z1, rgb, kind="body"):
        pts = [(x, y, z) for z in (z0, z1) for y in (y0, y1) for x in (x0, x1)]
        self.add(pts, [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)], rgb, kind)

    def prism_y(self, prof, y0, y1, rgb, kind="body"):
        """convex (x, z) polygon extruded along y"""
        n = len(prof)
        pts = [(x, y0, z) for x, z in prof] + [(x, y1, z) for x, z in prof]
        faces = [tuple(range(n)), tuple(range(n, 2 * n))] + [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
        self.add(pts, faces, rgb, kind)

    def prism_z(self, prof, z0, z1, rgb, kind="body"):
        """convex (x, y) polygon extruded along z"""
        n = len(prof)
        pts = [(x, y, z0) for x, y in prof] + [(x, y, z1) for x, y in prof]
        faces = [tuple(range(n)), tuple(range(n, 2 * n))] + [(i, (i + 1) % n, n + (i + 1) % n, n + i) for i in range(n)]
        self.add(pts, faces, rgb, kind)

    def bbox(self, kind=None):
        p = [q for k, _, pts, _ in self.solids if kind in (None, k) for q in pts]
        return tuple(min(q[i] for q in p) for i in range(3)), tuple(max(q[i] for q in p) for i in range(3))

    def tail_outlines(self):
        """[[(x, y), ...]] plan-view vertices of every tail solid"""
        return [sorted({(q[0], q[1]) for q in pts}) for k, _, pts, _ in self.solids if k == "tail"]

    def tails(self):
        """[(x0, x1, y0, y1, z0, z1)] of the tail solids"""
        out = []
        for k, _, pts, _ in self.solids:
            if k == "tail":
                out.append(tuple(f(q[i] for q in pts) for i in range(3) for f in (min, max)))
        return out


def stadium(w, h, z0, n=8):
    """closed (x, z) outline of a rounded slot w wide, h tall, bottom at z0"""
    r = h / 2
    out = []
    for i in range(n + 1):
        a = -math.pi / 2 + math.pi * i / n
        out.append((w / 2 - r + r * math.cos(a), z0 + r + r * math.sin(a)))
    for i in range(n + 1):
        a = math.pi / 2 + math.pi * i / n
        out.append((-w / 2 + r + r * math.cos(a), z0 + r + r * math.sin(a)))
    return out


# ---------------------------------------------------------------------------------------------------
def usbc():
    m = Model("Molex_105450-0101_gen")
    front = USBC_EDGE_Y + USBC_OVERHANG            # mouth plane, 4.505
    rear = front - USBC_LEN                        # -3.395
    wall = (USBC_W - 8.34) / 2                     # 0.30
    ho = 2.56 + 2 * wall                           # 3.16 shell proper; 3.24 over the top cover
    outer, inner = stadium(USBC_W, ho, 0.0), stadium(8.34, 2.56, wall)
    n = len(outer)
    for i in range(n):                             # shell wall as convex quads between the two outlines
        j = (i + 1) % n
        m.prism_y([outer[i], outer[j], inner[j], inner[i]], rear, front, STEEL)
    m.box(-2.9, 2.9, rear, front - 1.2, ho, USBC_H, STEEL)                       # top cover
    m.prism_y(stadium(8.34, 2.56, wall), rear, front - 4.90, BLACK)              # housing behind the tongue
    tip = front - 0.20
    m.box(-6.69 / 2, 6.69 / 2, tip - 4.50, tip, 1.58 - 0.35, 1.58 + 0.35, TONGUE)
    for k in range(12):                            # contacts, 0.5 pitch, both faces of the tongue
        x = -2.75 + k * 0.5
        m.box(x - 0.125, x + 0.125, tip - 3.4, tip - 0.5, 1.93, 1.96, GOLD)
        m.box(x - 0.125, x + 0.125, tip - 3.4, tip - 0.5, 1.20, 1.23, GOLD)
    for x in [-3.0 + 0.5 * k for k in range(6)] + [0.5 + 0.5 * k for k in range(6)]:   # A-row SMT tails
        m.box(x - 0.125, x + 0.125, -3.56, rear, 0.0, 0.12, GOLD)
    for sx in (-1, 1):                             # shell tails: 8.64 apart, 0.30 thick, into the slots
        x0, x1 = sorted((sx * (8.64 / 2 - 0.15), sx * (8.64 / 2 + 0.15)))
        for yc, wd in ((2.555, 1.50), (-2.805, 1.00)):
            m.box(x0, x1, yc - wd / 2, yc + wd / 2, 0.0, 1.3, STEEL)
            m.box(x0, x1, yc - wd / 2, yc + wd / 2, -USBC_TAIL_L, 0.0, STEEL, "tail")
    return m


def sfp_host():
    m = Model("Molex_74441-0010_gen")
    px = -7.1 + 0.90                                # pegs: datum A + 0.90
    face = px - 3.98                                # card-slot face (towards the cage mouth, -x)
    back = face + 7.95
    hw = 5.5
    m.box(face, back, -hw, hw, 0.0, 2.6, BLACK)                         # below the slot
    m.box(face, back, -hw, hw, 2.6 + 1.35, SFP_H, BLACK)                # above the slot
    m.box(face, back, -hw, -4.7, 2.6, 3.95, BLACK)                      # slot ends (slot 9.4 wide)
    m.box(face, back, 4.7, hw, 2.6, 3.95, BLACK)
    m.box(face + 6.0, back, -4.7, 4.7, 2.6, 3.95, DARK)                 # slot floor, 6.0 deep
    m.box(face - 0.28, face, -hw, hw, 0.0, 0.8, BLACK)                  # 0.28 lip
    for k in range(10):                                                 # contacts in the slot + SMT leads
        y = -3.4 + 0.8 * k
        m.box(face + 0.6, face + 5.5, y - 0.15, y + 0.15, 2.6, 2.68, GOLD)
        m.box(-11.2, face - 0.28, y - 0.2, y + 0.2, 0.0, 0.2, GOLD)
        y2 = 3.4 - 0.8 * k
        m.box(back, -1.2, y2 - 0.2, y2 + 0.2, 0.0, 0.2, GOLD)
    for y in (-4.8, 4.8):                                               # guide pegs d1.40 into the d1.55 holes
        oct_ = [(px + 0.7 * math.cos(math.pi * (2 * i + 1) / 8), y + 0.7 * math.sin(math.pi * (2 * i + 1) / 8))
                for i in range(8)]
        m.prism_z(oct_, -SFP_PEG_L, 0.0, BLACK, "tail")
    return m


# cage tails in the footprint frame: (x, y, orientation) -- 'x': sheet in the side-wall plane (0.7 along x),
# 'y': sheet across the cage (floor tabs 0.7 along y, rear EMI pins 0.5 along y)
def cage_tails():
    X, top, bot = CAGE_X_DATUM, -7.125, 7.125
    t = [(X + d, top, "x") for d in (4.5, 14.5, 24.5, 27.3, 32.0, 34.5, 37.0)]
    t += [(X + d, bot, "x") for d in (9.5, 19.5, 27.3, 29.5, 32.0, 37.0, 39.5)]
    t += [(X + 24.5, top + 5.675, "y"), (X + 4.5, top + 8.575, "y"), (X + 24.5, top + 11.075, "y")]
    t += [(X + 41.6, top + d, "r") for d in (2.325, 7.125, 11.925)]
    return t


def cage():
    m = Model("TE_2007194-1_gen")
    t, h, w = CAGE_T, CAGE_H, CAGE_W / 2
    x0 = CAGE_X_DATUM - CAGE_FRONT_OVERHANG          # open front, -48.6
    x1 = t / 2                                       # rear wall centred on the EMI pin row
    m.box(x0, x1, -w, w, h - t, h, STEEL)                               # top
    m.box(x0, x1, -w, -w + t, 0.0, h - t, STEEL)                        # side walls (centred on the tail rows)
    m.box(x0, x1, w - t, w, 0.0, h - t, STEEL)
    m.box(x1 - t, x1, -w + t, w - t, 0.0, h - t, STEEL)                 # rear wall
    m.box(x0, x0 + 35.0, -w + t, w - t, 0.0, t, STEEL)                  # floor, 35.0 (AN) from the front
    for k in range(7):                                                  # EMI spring collar: top and sides
        y = -6.3 + k * 2.0
        m.box(x0 + 0.4, x0 + 5.0, y - 0.7, y + 0.7, h, h + 0.3, TIN)
    for k in range(4):
        z = 1.5 + k * 2.1
        m.box(x0 + 0.4, x0 + 5.0, -w - 0.3, -w, z - 0.7, z + 0.7, TIN)
        m.box(x0 + 0.4, x0 + 5.0, w, w + 0.3, z - 0.7, z + 0.7, TIN)
    for i in range(4):                                                  # vent holes (d2.0, 9.0 pitch, G / AS)
        for yy, off in ((-3.95, 16.3), (0.0, 11.8), (3.95, 16.3)):
            cx = x0 + off + 9.0 * i
            if cx > -3:
                continue
            m.prism_z([(cx + math.cos(math.pi * a / 4), yy + math.sin(math.pi * a / 4)) for a in range(8)],
                      h, h + 0.02, BLACK)
    for x, y, o in cage_tails():
        if o == "x":
            m.box(x - 0.35, x + 0.35, y - t / 2, y + t / 2, -CAGE_TAIL_L, 0.0, STEEL, "tail")
        elif o == "y":
            m.box(x - t / 2, x + t / 2, y - 0.35, y + 0.35, -CAGE_TAIL_L, 0.0, STEEL, "tail")
        else:
            m.box(x - t / 2, x + t / 2, y - 0.25, y + 0.25, -CAGE_TAIL_L, 0.0, STEEL, "tail")
    return m


MODELS = {"usbc": usbc, "sfp": sfp_host, "cage": cage}


# ---------------------------------------------------------------------------------------------------
# AP214 writer: one MANIFOLD_SOLID_BREP per convex solid, planar faces, shared edges, per-solid colour.
def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _unit(a):
    n = math.sqrt(sum(c * c for c in a))
    return (a[0] / n, a[1] / n, a[2] / n)


def _newell(pts):
    n = [0.0, 0.0, 0.0]
    for i, p in enumerate(pts):
        q = pts[(i + 1) % len(pts)]
        n[0] += (p[1] - q[1]) * (p[2] + q[2])
        n[1] += (p[2] - q[2]) * (p[0] + q[0])
        n[2] += (p[0] - q[0]) * (p[1] + q[1])
    return tuple(n)


def step_text(model):
    L = []

    def e(s):
        L.append(s)
        return len(L) + 99          # entity ids start at #100

    def fmt(v):
        return "(" + ",".join("%.6f" % (c + 0.0) for c in v) + ")"

    hdr = [
        "#1=APPLICATION_CONTEXT('automotive design');",
        "#2=APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#1);",
        "#3=PRODUCT_CONTEXT('',#1,'mechanical');",
        f"#4=PRODUCT('{model.name}','{model.name}','',(#3));",
        "#5=PRODUCT_DEFINITION_FORMATION('','',#4);",
        "#6=PRODUCT_DEFINITION_CONTEXT('part definition',#1,'design');",
        "#7=PRODUCT_DEFINITION('design','',#5,#6);",
        "#8=PRODUCT_DEFINITION_SHAPE('','',#7);",
        "#9=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));",
        "#10=(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.));",
        "#11=(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT());",
        "#12=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),#9,'distance_accuracy_value','');",
        "#13=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#12))"
        "GLOBAL_UNIT_ASSIGNED_CONTEXT((#9,#10,#11))REPRESENTATION_CONTEXT('',''));",
        "#14=CARTESIAN_POINT('',(0.,0.,0.));", "#15=DIRECTION('',(0.,0.,1.));", "#16=DIRECTION('',(1.,0.,0.));",
        "#17=AXIS2_PLACEMENT_3D('',#14,#15,#16);",
        "#18=PRODUCT_RELATED_PRODUCT_CATEGORY('part','',(#4));",
    ]
    breps, styled, colours = [], [], {}
    for kind, rgb, pts0, faces0 in model.solids:
        pts = [(x, -y, z) for x, y, z in pts0]            # footprint y down -> model y up
        c = tuple(sum(p[i] for p in pts) / len(pts) for i in range(3))
        vp = []
        for p in pts:
            cp = e(f"CARTESIAN_POINT('',{fmt(p)});")
            vp.append((cp, e(f"VERTEX_POINT('',#{cp});")))
        edges = {}

        def edge(a, b):
            key = (min(a, b), max(a, b))
            if key not in edges:
                i, j = key
                d = _sub(pts[j], pts[i])
                ln = math.sqrt(sum(q * q for q in d))
                dr = e(f"DIRECTION('',{fmt(_unit(d))});")
                vec = e(f"VECTOR('',#{dr},{ln:.6f});")
                line = e(f"LINE('',#{vp[i][0]},#{vec});")
                edges[key] = e(f"EDGE_CURVE('',#{vp[i][1]},#{vp[j][1]},#{line},.T.);")
            return edges[key], (a < b)

        fids = []
        for f in faces0:
            fp_ = [pts[i] for i in f]
            nrm = _newell(fp_)
            fc = tuple(sum(p[i] for p in fp_) / len(fp_) for i in range(3))
            if sum(nrm[i] * (fc[i] - c[i]) for i in range(3)) < 0:      # make the loop CCW seen from outside
                f = tuple(reversed(f))
                nrm = tuple(-q for q in nrm)
            nrm = _unit(nrm)
            oes = []
            for k in range(len(f)):
                ec, same = edge(f[k], f[(k + 1) % len(f)])
                oes.append(e(f"ORIENTED_EDGE('',*,*,#{ec},{'.T.' if same else '.F.'});"))
            loop = e("EDGE_LOOP('',(" + ",".join(f"#{o}" for o in oes) + "));")
            bound = e(f"FACE_OUTER_BOUND('',#{loop},.T.);")
            ref = _unit(_sub(pts[f[1]], pts[f[0]]))
            o_ = e(f"CARTESIAN_POINT('',{fmt(pts[f[0]])});")
            dz = e(f"DIRECTION('',{fmt(nrm)});")
            dx = e(f"DIRECTION('',{fmt(ref)});")
            ax = e(f"AXIS2_PLACEMENT_3D('',#{o_},#{dz},#{dx});")
            pl = e(f"PLANE('',#{ax});")
            fids.append(e(f"ADVANCED_FACE('',(#{bound}),#{pl},.T.);"))
        sh = e("CLOSED_SHELL('',(" + ",".join(f"#{i}" for i in fids) + "));")
        br = e(f"MANIFOLD_SOLID_BREP('{kind}',#{sh});")
        breps.append(br)
        if rgb not in colours:
            col = e("COLOUR_RGB('',%.3f,%.3f,%.3f);" % rgb)
            fac = e(f"FILL_AREA_STYLE_COLOUR('',#{col});")
            fas = e(f"FILL_AREA_STYLE('',(#{fac}));")
            ssf = e(f"SURFACE_STYLE_FILL_AREA(#{fas});")
            sss = e(f"SURFACE_SIDE_STYLE('',(#{ssf}));")
            ssu = e(f"SURFACE_STYLE_USAGE(.BOTH.,#{sss});")
            colours[rgb] = e(f"PRESENTATION_STYLE_ASSIGNMENT((#{ssu}));")
        styled.append(e(f"STYLED_ITEM('',(#{colours[rgb]}),#{br});"))
    rep = e("ADVANCED_BREP_SHAPE_REPRESENTATION('',(#17," + ",".join(f"#{b}" for b in breps) + "),#13);")
    e(f"SHAPE_DEFINITION_REPRESENTATION(#8,#{rep});")
    e("MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',(" + ",".join(f"#{s}" for s in styled) + "),#13);")
    body = [f"#{i + 100}={s}" for i, s in enumerate(L)]
    return ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('generated by hardware/rev2/lib/gen_models.py'),'2;1');\n"
            f"FILE_NAME('{model.name}.step','',(''),(''),'gen_models.py','','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n"
            + "\n".join(hdr + body) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def main():
    os.makedirs(OUT, exist_ok=True)
    for fn in MODELS.values():
        m = fn()
        with open(os.path.join(OUT, m.name + ".step"), "w") as fh:
            fh.write(step_text(m))


if __name__ == "__main__":
    main()
