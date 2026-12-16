#!/usr/bin/env python3
"""
Generate authentic KiCad 9 Schematic (.kicad_sch) for OpenSFP-USB Rev 1.0
from the single-source-of-truth board_spec.py component database.
"""

import uuid
from pathlib import Path
from typing import List, Tuple

from board_spec import Component, build_components_and_zones

OUT_DIR = Path(__file__).resolve().parent.parent / "kicad"


def det_uuid(seed: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_DNS, f"opensfp-usb.k9.sch.{seed}"))


def generate_kicad_sch(components: List[Component]) -> Path:
    lines: List[str] = []
    lines.append('(kicad_sch (version 20250114) (generator "opensfp_eda_k9") (generator_version "9.0")')
    lines.append(f'  (uuid "{det_uuid("root")}")')
    lines.append('  (paper "A2")')
    lines.append('  (title_block')
    lines.append('    (title "OpenSFP-USB Rev 1.0 — USB-C (20Gbps) to 10GbE SFP+ Optical Bridge")')
    lines.append('    (date "2026-12-16")')
    lines.append('    (rev "1.0")')
    lines.append('    (company "OpenSFP-USB Open Hardware (CERN-OHL-S-2.0)")')
    lines.append('    (comment 1 "USB-C: Infineon CYUSB4024 (FX20) | FPGA: Lattice LFE5UM5G-25F | 10G PHY: TI TLK10232")')
    lines.append('    (comment 2 "100% Open-Source Silicon Path — Zero Licensed IP Cores — 6-Layer JLCPCB JLC06161H-3313")')
    lines.append('  )')

    # Library symbols
    lines.append('  (lib_symbols')
    for c in components:
        lib_id = f"OpenSFP:{c.ref}_SYM"
        unique_pins: List[Tuple[str, str]] = []
        seen = set()
        for p in c.pads:
            if not p.net:
                continue
            if len(c.pads) > 24 and p.net in seen:
                continue
            seen.add(p.net)
            unique_pins.append((p.num, p.net))
        if not unique_pins:
            unique_pins = [("1", "GND")]
        left_p = unique_pins[: (len(unique_pins) + 1) // 2]
        right_p = unique_pins[(len(unique_pins) + 1) // 2 :]
        n_rows = max(len(left_p), len(right_p), 1)
        box_h = max(5.08, (n_rows + 1) * 2.54)
        box_w = 25.40 if len(unique_pins) > 8 else 12.70
        hw, hh = box_w / 2.0, box_h / 2.0

        lines.append(f'    (symbol "{lib_id}" (in_bom yes) (on_board yes)')
        lines.append(f'      (property "Reference" "{c.ref[0]}" (at 0 {hh + 2.54:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'      (property "Value" "{c.value}" (at 0 {-hh - 2.54:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'      (property "Footprint" "OpenSFP:{c.package}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))')
        lines.append(f'      (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))')
        lines.append(f'      (property "MPN" "{c.mpn}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))')
        lines.append(f'      (symbol "{c.ref}_SYM_0_1"')
        lines.append(f'        (rectangle (start {-hw:.2f} {hh:.2f}) (end {hw:.2f} {-hh:.2f}) (stroke (width 0.254) (type default)) (fill (type background)))')
        lines.append('      )')
        lines.append(f'      (symbol "{c.ref}_SYM_1_1"')
        for i, (pnum, pname) in enumerate(left_p):
            py = hh - 2.54 * (i + 1)
            lines.append(f'        (pin bidirectional line (at {-hw - 2.54:.2f} {py:.2f} 0) (length 2.54) (name "{pname}" (effects (font (size 0.9 0.9)))) (number "{pnum}" (effects (font (size 0.9 0.9)))))')
        for i, (pnum, pname) in enumerate(right_p):
            py = hh - 2.54 * (i + 1)
            lines.append(f'        (pin bidirectional line (at {hw + 2.54:.2f} {py:.2f} 180) (length 2.54) (name "{pname}" (effects (font (size 0.9 0.9)))) (number "{pnum}" (effects (font (size 0.9 0.9)))))')
        lines.append('      )')
        lines.append('    )')
    lines.append('  )')

    # Zone frames
    zone_boxes = [
        ("ZONE 1: USB-C 20Gbps & ESD",        20.32,  20.32, 132.08, 177.80),
        ("ZONE 2: Infineon FX20 (CYUSB4024)", 139.70, 20.32, 274.32, 177.80),
        ("ZONE 3: Lattice ECP5-5G FPGA",      281.94, 20.32, 429.26, 223.52),
        ("ZONE 4: TI TLK10232 & SFP+ Cage",   436.88, 20.32, 574.04, 223.52),
        ("ZONE 5: 156.25MHz LVDS Clock Tree",  20.32, 187.96, 274.32, 281.94),
        ("ZONE 6: Power Management (5V->1V)",  20.32, 292.10, 574.04, 396.24),
    ]
    for title, x1, y1, x2, y2 in zone_boxes:
        lines.append(f'  (polyline (pts (xy {x1:.2f} {y1:.2f}) (xy {x2:.2f} {y1:.2f}) (xy {x2:.2f} {y2:.2f}) (xy {x1:.2f} {y2:.2f}) (xy {x1:.2f} {y1:.2f})) (stroke (width 0.3) (type dash)) (uuid "{det_uuid("box-" + title)}"))')
        lines.append(f'  (text "{title}" (at {x1 + 2.54:.2f} {y1 + 5.08:.2f} 0) (effects (font (size 2.54 2.54) bold) (justify left)) (uuid "{det_uuid("txt-" + title)}"))')

    cursors = {
        "USB":  [45.72, 55.88],
        "FX20": [182.88, 96.52],
        "FPGA": [345.44, 114.30],
        "PHY":  [497.84, 96.52],
        "CLK":  [55.88, 226.06],
        "PWR":  [48.26, 325.12],
    }

    for c in components:
        if c.ref in ("J1", "D1", "D2", "R1", "R2", "C10", "C11", "C12", "C13"):
            z = "USB"
        elif c.ref in ("U1", "Y1", "C1", "C2", "J4"):
            z = "FX20"
        elif c.ref in ("U2", "U3", "R11") or c.ref.startswith("C2") or c.ref.startswith("C3") or c.ref.startswith("C4"):
            z = "FPGA"
        elif c.ref in ("U4", "J2", "J3", "FB1", "FB2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "C14", "C15", "C16", "C17") or c.ref.startswith("LED") or c.ref.startswith("R_LED"):
            z = "PHY"
        elif c.ref in ("Y2", "U5", "C18", "C19", "C20", "C21", "C22", "C23", "C24", "C25", "C59"):
            z = "CLK"
        else:
            z = "PWR"

        sx, sy = cursors[z]
        cursors[z][0] += 35.56
        if z == "USB" and cursors[z][0] > 118.0:
            cursors[z] = [45.72, cursors[z][1] + 27.94]
        elif z == "FX20" and cursors[z][0] > 260.0:
            cursors[z] = [165.10, cursors[z][1] + 38.10]
        elif z == "FPGA" and cursors[z][0] > 415.0:
            cursors[z] = [302.26, cursors[z][1] + 25.40]
        elif z == "PHY" and cursors[z][0] > 555.0:
            cursors[z] = [457.20, cursors[z][1] + 25.40]
        elif z == "CLK" and cursors[z][0] > 260.0:
            cursors[z] = [55.88, cursors[z][1] + 25.40]
        elif z == "PWR" and cursors[z][0] > 555.0:
            cursors[z] = [48.26, cursors[z][1] + 17.78]

        lines.append(f'  (symbol (lib_id "OpenSFP:{c.ref}_SYM") (at {sx:.2f} {sy:.2f} 0) (unit 1) (in_bom yes) (on_board yes) (uuid "{det_uuid("inst-" + c.ref)}")')
        lines.append(f'    (property "Reference" "{c.ref}" (at {sx:.2f} {sy - 5.08:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'    (property "Value" "{c.value}" (at {sx:.2f} {sy + 5.08:.2f} 0) (effects (font (size 1.27 1.27))))')
        lines.append(f'    (property "Footprint" "OpenSFP:{c.package}" (at {sx:.2f} {sy:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))')
        lines.append(f'    (property "Datasheet" "" (at {sx:.2f} {sy:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))')
        lines.append(f'    (property "MPN" "{c.mpn}" (at {sx:.2f} {sy:.2f} 0) (effects (font (size 1.27 1.27)) (hide yes)))')
        lines.append('  )')

    lines.append('  (sheet_instances (path "/" (page "1")))')
    lines.append(')')
    out = OUT_DIR / "opensfp_usb.kicad_sch"
    out.write_text("\n".join(lines) + "\n")
    return out


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    components, _ = build_components_and_zones()
    out = generate_kicad_sch(components)
    print(f"Generated KiCad 9 schematic: {out}")


if __name__ == "__main__":
    main()
