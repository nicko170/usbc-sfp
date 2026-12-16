#!/usr/bin/env python3
"""
Generate authentic datasheet-dimensioned KiCad 9 ISO-10303-21 AP214 STEP (.step)
and VRML (.wrl) 3D models matching SFF-8431 / SFF-8432 and KiCad's official
Connector_SFP_and_Cage specification:
  1. hardware/3d/SFP_Plus_Cage_TE_2007198.step (.wrl)
     TE Connectivity 2007198-1 1x1 SFP+ Press-Fit EMI Cage (48.7 x 14.5 x 9.75 mm)
     - Origin (0,0,0) = center of rear wall at PCB top surface (X=0 rear wall,
       X=+41.6 mm PCB front edge, X=+48.7 mm open front bezel w/ EMI fingers).
  2. hardware/3d/SFP_Plus_Conn_Molex_74441.step (.wrl)
     Molex 74441-0010 20-Pin SFP+ SMT Host Connector
     - Origin (0,0,0) = connector center (X = +6.2 mm from cage rear).
     - Card-edge mating slot opens toward +X (receiving SFP+ transceiver PCB).
"""

from pathlib import Path
from typing import List, Tuple

OUT_DIR = Path(__file__).resolve().parent.parent / "3d"
S = 1.0 / 2.54  # mm -> KiCad VRML units

BoxSpec = Tuple[float, float, float, float, float, float, Tuple[float, float, float]]


# ---------------------------------------------------------------------------
# Pure-Python ISO-10303-21 AP214 Colored Solid STEP Writer (OpenCASCADE-native)
# ---------------------------------------------------------------------------

def write_step_boxes(name: str, boxes: List[BoxSpec], path: Path):
    """Write a watertight multi-solid AP214 STEP file with per-solid RGB colors."""
    ents: List[str] = []

    def add(s: str) -> int:
        idx = len(ents) + 1
        ents.append(f"#{idx} = {s};")
        return idx

    e_app_ctx = add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{e_app_ctx})")
    e_prod_ctx = add(f"PRODUCT_CONTEXT('',#{e_app_ctx},'mechanical')")
    e_prod = add(f"PRODUCT('{name}','{name}','',(#{e_prod_ctx}))")
    e_pdf = add(f"PRODUCT_DEFINITION_FORMATION('','',#{e_prod})")
    e_pdc = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{e_app_ctx},'design')")
    e_pd = add(f"PRODUCT_DEFINITION('design','',#{e_pdf},#{e_pdc})")
    e_pds = add(f"PRODUCT_DEFINITION_SHAPE('','',#{e_pd})")
    add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{e_prod}))")

    e_lu = add("( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) )")
    e_au = add("( NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.) )")
    e_su = add("( NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT() )")
    e_unc = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#{e_lu},'distance_accuracy_value','confusion accuracy')")
    e_ctx = add(f"( GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{e_unc})) GLOBAL_UNIT_ASSIGNED_CONTEXT((#{e_lu},#{e_au},#{e_su})) REPRESENTATION_CONTEXT('Context #1','3D Context with UNIT and UNCERTAINTY') )")

    e_origin = add("CARTESIAN_POINT('',(0.,0.,0.))")
    e_dz = add("DIRECTION('',(0.,0.,1.))")
    e_dx = add("DIRECTION('',(1.,0.,0.))")
    e_axis0 = add(f"AXIS2_PLACEMENT_3D('',#{e_origin},#{e_dz},#{e_dx})")

    # Cache unique colors -> PRESENTATION_STYLE_ASSIGNMENT
    style_cache = {}

    def get_style(rgb: Tuple[float, float, float]) -> int:
        key = (round(rgb[0], 3), round(rgb[1], 3), round(rgb[2], 3))
        if key not in style_cache:
            c = add(f"COLOUR_RGB('',{key[0]:.4f},{key[1]:.4f},{key[2]:.4f})")
            fas_c = add(f"FILL_AREA_STYLE_COLOUR('',#{c})")
            fas = add(f"FILL_AREA_STYLE('',(#{fas_c}))")
            ssfa = add(f"SURFACE_STYLE_FILL_AREA(#{fas})")
            sss = add(f"SURFACE_SIDE_STYLE('',(#{ssfa}))")
            ssu = add(f"SURFACE_STYLE_USAGE(.BOTH.,#{sss})")
            psa = add(f"PRESENTATION_STYLE_ASSIGNMENT((#{ssu}))")
            style_cache[key] = psa
        return style_cache[key]

    solid_ids: List[int] = []
    styled_ids: List[int] = []

    # 6 outward-oriented faces of a canonical box (vertices 0..7)
    # 0:(x0,y0,z0), 1:(x1,y0,z0), 2:(x1,y1,z0), 3:(x0,y1,z0)
    # 4:(x0,y0,z1), 5:(x1,y0,z1), 6:(x1,y1,z1), 7:(x0,y1,z1)
    # 12 canonical directed edges (v_start, v_end)
    edge_defs = [
        (0, 1), (1, 2), (2, 3), (3, 0),  # bottom 0..3
        (4, 5), (5, 6), (6, 7), (7, 4),  # top    4..7
        (0, 4), (1, 5), (2, 6), (3, 7),  # vert   8..11
    ]
    # Faces: (outward normal, ref_dir, [(edge_idx, same_sense), ...]) CCW looking from outside!
    face_defs = [
        ((0., 0., -1.), (1., 0., 0.), [(3, False), (2, False), (1, False), (0, False)]),  # -Z
        ((0., 0.,  1.), (1., 0., 0.), [(4, True),  (5, True),  (6, True),  (7, True)]),   # +Z
        ((0., -1., 0.), (1., 0., 0.), [(0, True),  (9, True),  (4, False), (8, False)]),  # -Y
        ((0.,  1., 0.), (1., 0., 0.), [(2, True),  (11, True), (6, False), (10, False)]), # +Y
        ((-1., 0., 0.), (0., 1., 0.), [(3, True),  (8, True),  (7, False), (11, False)]), # -X
        (( 1., 0., 0.), (0., 1., 0.), [(1, True),  (10, True), (5, False), (9, False)]),  # +X
    ]

    for cx, cy, cz, sx, sy, sz, rgb in boxes:
        x0, x1 = cx - sx / 2.0, cx + sx / 2.0
        y0, y1 = cy - sy / 2.0, cy + sy / 2.0
        z0, z1 = cz - sz / 2.0, cz + sz / 2.0
        coords = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]
        v_ids = []
        p_ids = []
        for vx, vy, vz in coords:
            pid = add(f"CARTESIAN_POINT('',({vx:.5f},{vy:.5f},{vz:.5f}))")
            vid = add(f"VERTEX_POINT('',#{pid})")
            p_ids.append(pid)
            v_ids.append(vid)

        ec_ids = []
        for a, b in edge_defs:
            ax, ay, az = coords[a]
            bx, by, bz = coords[b]
            dx, dy, dz = bx - ax, by - ay, bz - az
            mag = (dx * dx + dy * dy + dz * dz) ** 0.5
            did = add(f"DIRECTION('',({dx/mag:.5f},{dy/mag:.5f},{dz/mag:.5f}))")
            vec = add(f"VECTOR('',#{did},1.)")
            ln = add(f"LINE('',#{p_ids[a]},#{vec})")
            ec = add(f"EDGE_CURVE('',#{v_ids[a]},#{v_ids[b]},#{ln},.T.)")
            ec_ids.append(ec)

        f_ids = []
        psa = get_style(rgb)
        for norm, refd, elist in face_defs:
            oe_ids = []
            for eidx, sense in elist:
                s_str = ".T." if sense else ".F."
                oe_ids.append(add(f"ORIENTED_EDGE('',*,*,#{ec_ids[eidx]},{s_str})"))
            eloop = add(f"EDGE_LOOP('',({','.join(f'#{i}' for i in oe_ids)}))")
            fb = add(f"FACE_BOUND('',#{eloop},.T.)")
            # Plane point = first vertex of first edge
            fv = edge_defs[elist[0][0]][0 if elist[0][1] else 1]
            dn = add(f"DIRECTION('',({norm[0]:.1f},{norm[1]:.1f},{norm[2]:.1f}))")
            dr = add(f"DIRECTION('',({refd[0]:.1f},{refd[1]:.1f},{refd[2]:.1f}))")
            ax3 = add(f"AXIS2_PLACEMENT_3D('',#{p_ids[fv]},#{dn},#{dr})")
            pln = add(f"PLANE('',#{ax3})")
            af = add(f"ADVANCED_FACE('',(#{fb}),#{pln},.T.)")
            f_ids.append(af)
            styled_ids.append(add(f"STYLED_ITEM('color',(#{psa}),#{af})"))

        cs = add(f"CLOSED_SHELL('',({','.join(f'#{i}' for i in f_ids)}))")
        ms = add(f"MANIFOLD_SOLID_BREP('',#{cs})")
        solid_ids.append(ms)

    rep_items = ",".join(f"#{i}" for i in [e_axis0] + solid_ids)
    e_rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION('',({rep_items}),#{e_ctx})")
    add(f"SHAPE_DEFINITION_REPRESENTATION(#{e_pds},#{e_rep})")
    add(f"MECHANICAL_DESIGN_GEOMETRIC_PRESENTATION_REPRESENTATION('',({','.join(f'#{i}' for i in styled_ids)}),#{e_ctx})")

    header = f"""ISO-10303-21;
HEADER;
FILE_DESCRIPTION(('OpenSFP-USB {name}'),'2;1');
FILE_NAME('{name}.step','2026-12-16T00:00:00',('OpenSFP-USB'),('OpenSFP-USB'),'OpenSFP','OpenSFP','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN {{ 1 0 10303 214 1 1 1 1 }}'));
ENDSEC;
DATA;
"""
    path.write_text(header + "\n".join(ents) + "\nENDSEC;\nEND-ISO-10303-21;\n")


def write_wrl_boxes(name: str, boxes: List[BoxSpec], path: Path):
    parts = ["#VRML V2.0 utf8", f"# {name}"]
    for cx, cy, cz, sx, sy, sz, rgb in boxes:
        r, g, b = rgb
        x0, x1 = (cx - sx / 2.0) * S, (cx + sx / 2.0) * S
        y0, y1 = (cy - sy / 2.0) * S, (cy + sy / 2.0) * S
        z0, z1 = (cz - sz / 2.0) * S, (cz + sz / 2.0) * S
        pts = [
            (x0, y0, z0), (x1, y0, z0), (x1, y1, z0), (x0, y1, z0),
            (x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1),
        ]
        pts_str = ",".join(f"{x:.5f} {y:.5f} {z:.5f}" for x, y, z in pts)
        parts.append(f"""Shape {{
  geometry IndexedFaceSet {{
    creaseAngle 0.50
    coordIndex [0,3,2,-1,0,2,1,-1,4,5,6,-1,4,6,7,-1,0,1,5,-1,0,5,4,-1,2,3,7,-1,2,7,6,-1,0,4,7,-1,0,7,3,-1,1,2,6,-1,1,6,5,-1]
    coord Coordinate {{ point [{pts_str}] }}
  }}
  appearance Appearance {{
    material Material {{
      ambientIntensity 0.25
      diffuseColor {r:.3f} {g:.3f} {b:.3f}
      specularColor 0.650 0.650 0.650
      emissiveColor 0.0 0.0 0.0
      transparency 0.0
      shininess 0.70
    }}
  }}
}}""")
    path.write_text("\n".join(parts) + "\n")


def build_sfp_cage_boxes() -> List[BoxSpec]:
    """TE Connectivity 2007198-1 1x1 SFP+ Press-Fit Cage (48.7 x 14.5 x 9.75 mm).
    Origin at rear wall center (x=0). Open front bezel with EMI fingers at x=+48.7."""
    nickel = (0.72, 0.74, 0.77)
    nickel_dark = (0.56, 0.58, 0.61)
    spring = (0.80, 0.76, 0.68)
    t = 0.30
    L, W, H = 48.70, 14.50, 9.75

    boxes: List[BoxSpec] = [
        # Top wall w/ 3 stamped cooling slots
        (7.5, 0.0, H - t / 2, 15.0, W, t, nickel),
        (26.5, -5.85, H - t / 2, 23.0, 2.8, t, nickel),
        (26.5,  5.85, H - t / 2, 23.0, 2.8, t, nickel),
        (20.5, 0.0, H - t / 2, 1.8, 9.0, t, nickel),
        (26.5, 0.0, H - t / 2, 1.8, 9.0, t, nickel),
        (32.5, 0.0, H - t / 2, 1.8, 9.0, t, nickel),
        (43.35, 0.0, H - t / 2, 10.7, W, t, nickel),
        # Rear closed shield wall at X = 0 (facing U4)
        (t / 2, 0.0, H / 2, t, W, H, nickel_dark),
        # Bottom guide rails & front latch floor
        (31.85, -W / 2 + 1.6, t / 2, 33.7, 3.2, t, nickel_dark),
        (31.85,  W / 2 - 1.6, t / 2, 33.7, 3.2, t, nickel_dark),
        (44.85, 0.0, t / 2, 7.7, W, t, nickel_dark),
        (39.5, 0.0, 0.55, 3.2, 4.2, 0.5, spring),
    ]
    # Left & right side walls w/ stamped vent mullions
    for sign in (-1.0, 1.0):
        wy = sign * (W / 2 - t / 2)
        boxes.append((L / 2, wy, H - 1.4, L, t, 2.8, nickel))
        boxes.append((L / 2, wy, 1.4,     L, t, 2.8, nickel))
        boxes.append((7.5,  wy, H / 2, 15.0, t, H - 5.2, nickel))
        boxes.append((43.5, wy, H / 2, 10.4, t, H - 5.2, nickel))
        for mx in (19.0, 24.0, 29.0, 34.0):
            boxes.append((mx, wy, H / 2, 2.2, t, H - 5.2, nickel))
    # Front Bezel EMI Spring Fingers around +X opening (X = 46.5..48.7)
    for i in range(5):
        fy = -5.2 + i * 2.6
        boxes.append((47.2, fy, H + 0.35, 3.0, 1.7, 0.45, spring))
        boxes.append((48.55, fy, H + 0.08, 0.35, 1.7, 0.90, spring))
        boxes.append((47.2, fy, -0.35, 3.0, 1.7, 0.45, spring))
    for sign in (-1.0, 1.0):
        for i in range(3):
            fz = 2.0 + i * 2.8
            boxes.append((47.2, sign * (W / 2 + 0.35), fz, 3.0, 0.45, 1.7, spring))
            boxes.append((48.55, sign * (W / 2 + 0.08), fz, 0.35, 0.90, 1.7, spring))
    # Press-fit mounting pins
    for px, py in [
        (0.0, -4.8), (0.0, 0.0), (0.0, 4.8),
        (2.1, -7.125), (4.6, -7.125), (4.6, 7.125), (7.1, 7.125),
        (9.6, -7.125), (9.6, 7.125), (12.1, -7.125), (14.3, -7.125), (14.3, 7.125),
        (17.1, 7.125), (22.1, -7.125), (27.1, 7.125), (32.1, -7.125), (37.1, 7.125),
    ]:
        boxes.append((px, py, -0.95, 0.55, 0.55, 2.0, spring))
    return boxes


def build_sfp_conn_boxes() -> List[BoxSpec]:
    """Molex 74441-0010 20-Pin SFP+ SMT Host Connector (slot opens toward +X)."""
    lcp = (0.09, 0.09, 0.11)
    gold = (0.88, 0.70, 0.22)
    boxes: List[BoxSpec] = [
        (-2.6, 0.0, 2.6, 2.2, 11.2, 5.2, lcp),
        (1.1, 0.0, 4.35, 5.2, 11.2, 1.7, lcp),
        (1.1, 0.0, 0.85, 5.2, 11.2, 1.7, lcp),
        (1.1, -5.1, 2.6, 5.2, 1.0, 5.2, lcp),
        (1.1,  5.1, 2.6, 5.2, 1.0, 5.2, lcp),
        (0.0, -4.80, -0.75, 1.40, 1.40, 1.50, lcp),
        (0.0,  4.80, -0.75, 1.40, 1.40, 1.50, lcp),
    ]
    for i in range(10):
        yr = -3.40 + i * 0.80
        yf = -3.80 + i * 0.80
        boxes.append((-4.10, yr, 0.20, 1.6, 0.36, 0.35, gold))
        boxes.append((0.80,  yr, 3.35, 3.6, 0.32, 0.25, gold))
        boxes.append((4.10,  yf, 0.20, 1.6, 0.36, 0.35, gold))
        boxes.append((0.80,  yf, 1.85, 3.6, 0.32, 0.25, gold))
    return boxes


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cage = build_sfp_cage_boxes()
    conn = build_sfp_conn_boxes()
    write_step_boxes("SFP_Plus_Cage_TE_2007198", cage, OUT_DIR / "SFP_Plus_Cage_TE_2007198.step")
    write_wrl_boxes("SFP_Plus_Cage_TE_2007198",  cage, OUT_DIR / "SFP_Plus_Cage_TE_2007198.wrl")
    write_step_boxes("SFP_Plus_Conn_Molex_74441", conn, OUT_DIR / "SFP_Plus_Conn_Molex_74441.step")
    write_wrl_boxes("SFP_Plus_Conn_Molex_74441",  conn, OUT_DIR / "SFP_Plus_Conn_Molex_74441.wrl")
    print(f"Generated ISO-10303-21 AP214 STEP & VRML SFP+ models in {OUT_DIR}")


if __name__ == "__main__":
    main()
