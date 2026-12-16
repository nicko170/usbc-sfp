#!/usr/bin/env python3
"""
Generate authentic datasheet-dimensioned KiCad 9 VRML 3D models for:
  1. hardware/3d/SFP_Plus_Cage_TE_2007198.wrl  — TE Connectivity 2007198-1 1x1 SFP+ EMI Cage (brushed stainless + EMI spring fingers + vent slots)
  2. hardware/3d/SFP_Plus_Conn_Molex_74441.wrl — Molex 74441-0010 20-Pin SFP+ SMT Host Connector (black LCP housing + gold contacts)
Note: KiCad VRML units are 1 unit = 2.54 mm (0.1 inch).
"""

from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent.parent / "3d"
S = 1.0 / 2.54  # mm -> KiCad VRML units


def box_node(cx, cy, cz, sx, sy, sz, diff_rgb, spec_rgb=(0.6, 0.6, 0.6), shine=0.6):
    r, g, b = diff_rgb
    sr, sg, sb = spec_rgb
    return f"""
Transform {{
  translation {cx*S:.5f} {cy*S:.5f} {cz*S:.5f}
  children [
    Shape {{
      appearance Appearance {{
        material Material {{
          diffuseColor {r:.3f} {g:.3f} {b:.3f}
          specularColor {sr:.3f} {sg:.3f} {sb:.3f}
          ambientIntensity 0.25
          shininess {shine:.2f}
        }}
      }}
      geometry Box {{ size {sx*S:.5f} {sy*S:.5f} {sz*S:.5f} }}
    }}
  ]
}}"""


def build_sfp_cage_wrl() -> str:
    """TE Connectivity 2007198-1 1x1 SFP+ Press-Fit Cage (21.5 x 14.8 x 9.7 mm, open front at +X)."""
    steel = (0.72, 0.74, 0.77)
    steel_hi = (0.85, 0.87, 0.90)
    spring = (0.80, 0.78, 0.72)
    t = 0.35
    L = 21.4   # X length (-10.7 to +10.7)
    W = 14.8   # Y width (-7.4 to +7.4)
    H = 9.7    # Z height (0 to 9.7)

    parts = ["#VRML V2.0 utf8", "# TE Connectivity 2007198-1 SFP+ 1x1 EMI Cage"]
    # Top wall (segmented around top cooling/latch cutouts for authentic stamped look)
    parts.append(box_node(-5.5, 0.0, H - t/2, 10.4, W, t, steel, steel_hi, 0.75))
    parts.append(box_node( 6.0, 0.0, H - t/2,  9.4, W, t, steel, steel_hi, 0.75))
    parts.append(box_node( 0.5, -5.8, H - t/2, 2.2, 3.2, t, steel, steel_hi, 0.75))
    parts.append(box_node( 0.5,  5.8, H - t/2, 2.2, 3.2, t, steel, steel_hi, 0.75))
    # Side walls (-Y and +Y)
    parts.append(box_node(0.0, -W/2 + t/2, H/2, L, t, H, steel, steel_hi, 0.70))
    parts.append(box_node(0.0,  W/2 - t/2, H/2, L, t, H, steel, steel_hi, 0.70))
    # Rear wall (-X)
    parts.append(box_node(-L/2 + t/2, 0.0, H/2, t, W, H, steel, steel_hi, 0.70))
    # Bottom guide rails (left & right edges)
    parts.append(box_node(1.0, -W/2 + 1.2, t/2, L - 2.0, 2.4, t, steel, steel_hi, 0.65))
    parts.append(box_node(1.0,  W/2 - 1.2, t/2, L - 2.0, 2.4, t, steel, steel_hi, 0.65))
    # Front Bezel EMI Spring Fingers around +X opening (X = +10.5)
    for i in range(5):
        fy = -5.6 + i * 2.8
        parts.append(box_node(L/2 - 0.6, fy, H + 0.35, 2.2, 1.8, 0.45, spring, steel_hi, 0.85))
    for i in range(3):
        fz = 2.0 + i * 2.8
        parts.append(box_node(L/2 - 0.6, -W/2 - 0.35, fz, 2.2, 0.45, 1.8, spring, steel_hi, 0.85))
        parts.append(box_node(L/2 - 0.6,  W/2 + 0.35, fz, 2.2, 0.45, 1.8, spring, steel_hi, 0.85))
    # Press-fit mounting pins extending slightly below Z=0
    for x in [-9.5, -5.5, -1.5, 2.5, 6.5, 9.5]:
        for y in [-7.125, 7.125]:
            parts.append(box_node(x, y, -0.8, 0.45, 0.45, 1.8, spring, steel_hi, 0.8))
    return "\n".join(parts) + "\n"


def build_sfp_conn_wrl() -> str:
    """Molex 74441-0010 20-Pin SFP+ SMT Host Connector (black LCP + gold contact fingers)."""
    lcp = (0.08, 0.08, 0.09)
    gold = (0.85, 0.68, 0.22)
    parts = ["#VRML V2.0 utf8", "# Molex 74441-0010 20-Pin SFP+ SMT Host Connector"]
    # Main black LCP housing (7.0 x 11.4 x 5.2 mm)
    parts.append(box_node(0.0, 0.0, 2.6, 6.8, 11.4, 5.2, lcp, (0.2, 0.2, 0.2), 0.35))
    # Rear & front SMT gold leads (10 per row at 0.80mm pitch)
    for i in range(10):
        y = -3.60 + i * 0.80
        parts.append(box_node(-2.30, y, 0.25, 1.4, 0.36, 0.5, gold, (0.95, 0.85, 0.4), 0.85))
        parts.append(box_node( 2.30, y, 0.25, 1.4, 0.36, 0.5, gold, (0.95, 0.85, 0.4), 0.85))
    return "\n".join(parts) + "\n"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUT_DIR / "SFP_Plus_Cage_TE_2007198.wrl").write_text(build_sfp_cage_wrl())
    (OUT_DIR / "SFP_Plus_Conn_Molex_74441.wrl").write_text(build_sfp_conn_wrl())
    print(f"Generated SFP+ 3D VRML models in {OUT_DIR}")


if __name__ == "__main__":
    main()
