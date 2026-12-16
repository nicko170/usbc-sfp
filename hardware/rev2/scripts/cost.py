#!/usr/bin/env python3
"""Landed cost per board at qty 5/10/20 (MIT).

Assembly rules: https://jlcpcb.com/help/article/pcb-assembly-price ("Standard PCBA" column; a 6-layer board
with a BGA on a double-sided assembly), accessed 2026-12-16. The PCB price comes from scripts/pcb_quote.yaml,
recorded from a live JLC quote (or, while pending, the spec sec 9 estimate, labelled as such).
"""
import csv
import sys
from pathlib import Path

import yaml

HW = Path(__file__).resolve().parents[1]
RULES_SRC = "https://jlcpcb.com/help/article/pcb-assembly-price, Standard PCBA, accessed 2026-12-16"
RULES = dict(
    setup_double_side=51.12, stencil_double_side=16.42, handling_min=14.93, fixture_1_29=16.42,
    confirm_placement=0.45, feeder_per_unique_part=1.53,      # Standard PCBA: Basic and Extended
    smt_per_joint=0.0016, xray_tiers=[(10, 1.64), (50, 0.82), (200, 0.49), (500, 0.33), (1000, 0.25)],
    extended_fee_per_unique=0.0,   # Standard PCBA charges feeder loading for every part instead
)


def xray_unit(n):
    for upto, price in RULES["xray_tiers"]:
        if n <= upto:
            return price
    return RULES["xray_tiers"][-1][1]


def estimate(report_rows, qty, joints_per_board, xray_parts_per_board, pcb_total):
    """report_rows: jlc_stock.Row-like (count, unit_usd, basic). Returns totals in USD."""
    parts = sum(r.count * qty * r.unit_usd for r in report_rows)
    unique = len(report_rows)
    asm = (RULES["setup_double_side"] + RULES["stencil_double_side"] + RULES["handling_min"] +
           RULES["fixture_1_29"] + RULES["confirm_placement"] + unique * RULES["feeder_per_unique_part"] +
           joints_per_board * qty * RULES["smt_per_joint"] +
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
        e = estimate(rows, qty, stats["joints"], stats["xray_parts"], pcb)
        lines.append(f"| {qty} | ${e['parts']} | ${e['pcb']} | ${e['assembly']} | ${e['total']} | "
                     f"**${e['per_board']}** | {src} |")
    lines += ["", f"Joints per board: {stats['joints']}; X-ray parts per board: {stats['xray_parts']} "
              f"({', '.join(stats['xray_refs'])}); unique parts: {len(rows)}."]
    flagged = [r for r in rows if r.flag]
    lines += ["", "Stock flags: " + (", ".join(f"{r.lcsc} {r.flag}" for r in flagged) if flagged else "none")]
    (HW / "generated" / "cost.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    sys.path.insert(0, str(HW / "scripts"))
    main()
