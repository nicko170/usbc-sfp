#!/usr/bin/env python3
"""Landed cost per board at qty 5/10/20 (MIT).

Assembly: JLC **Economic PCBA**, single-sided (ledger ruling 2026-12-16). Eligibility checked against
https://jlcpcb.com/capabilities/pcb-assembly-capabilities (accessed 2026-12-16): Economic = "2,4,6-layers",
thickness "0.8mm - 1.6mm", "Single sided placement (SMT/Thru-hole)", min BGA pitch "0.5mm (center to
center)", min package "0402", ENIG offered for 1.6 mm green, "Standard stack-up only" -> 6 L, 1.6 mm,
JLC06161H-3313, 0.5 mm MBGA-132, 0402 passives and the THT cage / USB-C shell all qualify (BGA pitch is
exactly at the limit). Fees: https://jlcpcb.com/help/article/pcb-assembly-price, Economic PCBA column,
accessed 2026-12-16. THT joints (cage tails, USB-C shell legs) are priced as manual assembly per joint plus
the per-order hand-soldering labour. The PCB price comes from scripts/pcb_quote.yaml.
"""
import csv
import sys
from pathlib import Path

import yaml

HW = Path(__file__).resolve().parents[1]
RULES_SRC = ("https://jlcpcb.com/help/article/pcb-assembly-price (Economic PCBA) + "
             "https://jlcpcb.com/capabilities/pcb-assembly-capabilities, accessed 2026-12-16")
RULES = dict(
    setup=8.18, stencil=1.53, confirm_placement=0.45,
    feeder_per_unique_part=3.07,          # Economic: "Feeder loading $3.07 (Extend)" - Basic parts free
    smt_per_joint=0.0016, manual_per_joint=0.0164, hand_solder_labour=3.58,
    xray_tiers=[(10, 1.64), (50, 0.82), (200, 0.49), (500, 0.33), (1000, 0.25)],
)


def xray_unit(n):
    for upto, price in RULES["xray_tiers"]:
        if n <= upto:
            return price
    return RULES["xray_tiers"][-1][1]


def estimate(report_rows, qty, joints_per_board, xray_parts_per_board, pcb_total, tht_joints_per_board=0):
    """report_rows: jlc_stock.Row-like (count, unit_usd, basic). Returns totals in USD (Economic PCBA)."""
    parts = sum(r.count * qty * r.unit_usd for r in report_rows)
    extended = sum(1 for r in report_rows if not r.basic)
    asm = (RULES["setup"] + RULES["stencil"] + RULES["confirm_placement"] +
           extended * RULES["feeder_per_unique_part"] +
           joints_per_board * qty * RULES["smt_per_joint"] +
           (tht_joints_per_board * qty * RULES["manual_per_joint"] + RULES["hand_solder_labour"]
            if tht_joints_per_board else 0) +
           xray_parts_per_board * qty * xray_unit(xray_parts_per_board * qty))
    total = parts + pcb_total + asm
    return dict(parts=round(parts, 2), pcb=round(pcb_total, 2), assembly=round(asm, 2), total=round(total, 2),
                per_board=round(total / qty, 2))


def pcb_price(qty):
    q = yaml.safe_load(open(HW / "scripts" / "pcb_quote.yaml"))
    live = (q.get("live") or {}).get(qty)
    if live is not None:
        return float(live), f"live JLC quote {q['live_date']}"
    return float(q["spec_estimate_per_board"]) * qty, "SPEC ESTIMATE (spec sec 9, live quote pending)"


def main():
    import jlc_stock
    from jlc_bom_cpl import board_stats
    stats = board_stats()
    lines = ["# Landed cost estimate", "", f"Assembly rules: {RULES_SRC}.", ""]
    report = HW / "generated" / "stock_report.csv"
    rows = [jlc_stock.Row(r["lcsc"], r["comment"], int(r["count"]), int(r["stock"]), int(r["need"]),
                          r["basic"] == "True", r["preferred"] == "True", float(r["unit_usd"]), r["flag"])
            for r in csv.DictReader(open(report))]
    lines += ["| Qty | Parts | PCB | Assembly | Total | Per board | PCB source |", "|---|---|---|---|---|---|---|"]
    for qty in (5, 10, 20):
        pcb, src = pcb_price(qty)
        e = estimate(rows, qty, stats["joints"] - stats["tht_joints"], stats["xray_parts"], pcb, stats["tht_joints"])
        lines.append(f"| {qty} | ${e['parts']} | ${e['pcb']} | ${e['assembly']} | ${e['total']} | "
                     f"**${e['per_board']}** | {src} |")
    lines += ["", f"Board 80 x 42 mm, 6 L, single-sided Economic PCBA. THT joints (manual): {stats['tht_joints']}. "
              f"Joints per board: {stats['joints']}; X-ray parts per board: {stats['xray_parts']} "
              f"({', '.join(stats['xray_refs'])}); unique parts: {len(rows)}."]
    flagged = [r for r in rows if r.flag]
    lines += ["", "Stock flags: " + (", ".join(f"{r.lcsc} {r.flag}" for r in flagged) if flagged else "none")]
    (HW / "generated" / "cost.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.path.insert(0, str(HW / "scripts"))
    main()
