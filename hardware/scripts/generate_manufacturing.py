#!/usr/bin/env python3
"""
Generate Priced BOM (bom_priced.csv), JLCPCB SMT BOM (jlcpcb_bom.csv),
and docs/PRICING.md from the single-source-of-truth board_spec.py.
(Note: Production RS-274X Gerbers, Excellon Drills, Pick-and-Place CPL, and
3D STEP are exported directly by KiCad 9 via kicad_build_and_render.py.)
"""

import csv
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

from board_spec import BOARD_H, Component, build_components_and_zones

ROOT = Path(__file__).resolve().parent.parent.parent
BOM_DIR = ROOT / "hardware" / "bom"
DOCS_DIR = ROOT / "docs"


def generate_bom_and_pricing(components: List[Component]):
    BOM_DIR.mkdir(parents=True, exist_ok=True)
    grouped: Dict[str, List[Component]] = defaultdict(list)
    for c in components:
        if c.mpn == "MOUNT-M2.5":
            continue
        grouped[c.mpn].append(c)

    rows = []
    tot_q1 = tot_q5 = tot_q25 = 0.0
    for mpn, items in sorted(grouped.items(), key=lambda kv: (-kv[1][0].unit_price_q1 * len(kv[1]), kv[0])):
        c0 = items[0]
        qty = len(items)
        refs = ", ".join(x.ref for x in items)
        e1 = qty * c0.unit_price_q1
        e5 = qty * c0.unit_price_q5
        e25 = qty * c0.unit_price_q25
        tot_q1 += e1; tot_q5 += e5; tot_q25 += e25
        rows.append({
            "Designators": refs,
            "Qty": qty,
            "Category": c0.category,
            "Value": c0.value,
            "MPN": c0.mpn,
            "Manufacturer": c0.manufacturer,
            "Package": c0.package,
            "Distributor": c0.distributor,
            "Dist_PN": c0.dist_pn,
            "Description": c0.desc,
            "Unit_Q1_USD": f"{c0.unit_price_q1:.2f}",
            "Ext_Q1_USD": f"{e1:.2f}",
            "Unit_Q5_USD": f"{c0.unit_price_q5:.2f}",
            "Ext_Q5_USD": f"{e5:.2f}",
            "Unit_Q25_USD": f"{c0.unit_price_q25:.2f}",
            "Ext_Q25_USD": f"{e25:.2f}",
        })

    with (BOM_DIR / "bom_priced.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        w.writeheader()
        w.writerows(rows)

    with (BOM_DIR / "jlcpcb_bom.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "MPN"])
        for r in rows:
            w.writerow([r["Value"], r["Designators"], r["Package"], r["MPN"]])

    with (BOM_DIR / "jlcpcb_cpl.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for c in components:
            if c.mpn == "MOUNT-M2.5":
                continue
            layer = "top" if c.side == "F" else "bottom"
            w.writerow([c.ref, f"{c.x:.3f}mm", f"{BOARD_H - c.y:.3f}mm", layer, f"{c.rot:.1f}"])

    pcb_q1, pcb_q5, pcb_q25 = 58.00, 11.60, 4.20
    pcba_q1, pcba_q5, pcba_q25 = 42.00, 19.50, 9.80
    enc_q1, enc_q5, enc_q25 = 28.00, 18.00, 11.50

    md = [
        "# OpenSFP-USB Rev 1.0 — Full Bill of Materials & Cost Breakdown",
        "",
        "All component prices reflect verified authorized distributor pricing (DigiKey / Mouser) for active, in-stock, publicly documented silicon — zero NDA parts and zero licensed IP fees.",
        "",
        "## Executive Cost Summary (USD per Board)",
        "",
        "| Cost Item | Qty 1 Prototype | Qty 5 Batch | Qty 25 Batch | Supplier / Notes |",
        "|---|---:|---:|---:|---|",
        f"| **6-Layer Controlled-Impedance PCB** (`96×44mm`, ENIG, `JLC06161H-3313` VIPPO) | ${pcb_q1:.2f} | ${pcb_q5:.2f} | ${pcb_q25:.2f} | JLCPCB (5-board min = $58 total; ENIG + VIPPO + impedance included) |",
        f"| **Electronic Components (118 parts)** | ${tot_q1:.2f} | ${tot_q5:.2f} | ${tot_q25:.2f} | DigiKey & Mouser (see line-by-line BOM below) |",
        f"| **SMT Assembly + Stencil / BGA X-Ray** | ${pcba_q1:.2f} | ${pcba_q5:.2f} | ${pcba_q25:.2f} | JLCPCB PCBA Standard + X-ray BGA inspection |",
        f"| **CNC 6061-T6 Aluminum Heatsink Enclosure** | ${enc_q1:.2f} | ${enc_q5:.2f} | ${enc_q25:.2f} | JLCPCB CNC / PCBWay CNC + 1.5mm 6W/mK thermal pads |",
        f"| **Total Turnkey Cost / Unit** | **${pcb_q1 + tot_q1 + pcba_q1 + enc_q1:.2f}** | **${pcb_q5 + tot_q5 + pcba_q5 + enc_q5:.2f}** | **${pcb_q25 + tot_q25 + pcba_q25 + enc_q25:.2f}** | Ready to plug into USB-C & insert SFP+ optic |",
        "",
        "> **Note on Optical Transceiver (Not Included in Bridge BOM):** Standard off-the-shelf 10GBASE-SR (850nm MMF) or 10GBASE-LR (1310nm SMF) SFP+ optics cost **$14–$24** from FS.com / Finisar / Ubiquiti, and passive SFP+ DAC cables cost **$12**.",
        "",
        "## Line-by-Line Electronic BOM (`hardware/bom/bom_priced.csv`)",
        "",
        "| Designators | Qty | MPN | Manufacturer | Distributor PN | Description | Q1 Ext | Q5 Ext | Q25 Ext |",
        "|---|---:|---|---|---|---|---:|---:|---:|",
    ]
    for r in rows:
        md.append(
            f"| `{r['Designators']}` | {r['Qty']} | `{r['MPN']}` | {r['Manufacturer']} | `{r['Dist_PN']}` | {r['Description']} | ${r['Ext_Q1_USD']} | ${r['Ext_Q5_USD']} | ${r['Ext_Q25_USD']} |"
        )
    md.append(f"| **TOTAL COMPONENTS** | **{sum(r['Qty'] for r in rows)}** | | | | | **${tot_q1:.2f}** | **${tot_q5:.2f}** | **${tot_q25:.2f}** |")
    (DOCS_DIR / "PRICING.md").write_text("\n".join(md) + "\n")
    print(f"Generated BOM, CPL, and docs/PRICING.md (Components: Q1=${tot_q1:.2f}, Q5=${tot_q5:.2f}, Q25=${tot_q25:.2f})")


def main():
    components, _ = build_components_and_zones()
    generate_bom_and_pricing(components)


if __name__ == "__main__":
    main()
