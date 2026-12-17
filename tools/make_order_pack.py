#!/usr/bin/env python3
"""make_order_pack.py: assemble release/rev-a/ (JLC upload files, firmware, gateware, CLI, manifest).

Refuses if hardware/rev2 has uncommitted changes, if build/stock.json lists problems, if the CPL
and BOM designators disagree (DNP lines excluded), or if any input file is missing. It never
places an order; see docs/OWNER_ACTIONS.md.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import shutil
import subprocess
import sys

INPUTS = [  # (source relative to root, name in pack)
    ("hardware/rev2/fab/opensfp_rev2_gerbers.zip", "opensfp_rev2_gerbers.zip"),
    ("hardware/rev2/fab/bom_jlc.csv", "bom_jlc.csv"),
    ("hardware/rev2/fab/cpl_jlc.csv", "cpl_jlc.csv"),
    ("hardware/rev2/fab/opensfp_rev2.step", "opensfp_rev2.step"),
    # the product gateware (`make -C fpga/rev2 product`: USB3 Gen1 <-> CDC-NCM <-> 10GBASE-R, budget + timing
    # checked by tools/gowin_budget.py); `make bitstream` is only the USB loopback
    ("fpga/rev2/build/product/opensfp_rev2.fs", "opensfp_rev2.fs"),
    ("firmware/rp2040/build/opensfp_mgmt.uf2", "opensfp_mgmt.uf2"),
    ("software/opensfp-ctl/target/release/opensfp-ctl", "opensfp-ctl"),
    ("build/stock.json", "stock.json"),
]


def sha256(p):
    return hashlib.sha256(open(p, "rb").read()).hexdigest()


def sh(*cmd, cwd=None):
    try:
        return subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return ""


def bom_designators(path):
    out = set()
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            low = {k.strip().lower(): (v or "").strip() for k, v in r.items()}
            if "dnp" in low.get("comment", "").lower() or low.get("dnp", "").lower() in ("1", "yes", "true", "x"):
                continue
            out.update(d.strip() for d in low.get("designator", "").split(",") if d.strip())
    return out


def cpl_designators(path):
    with open(path, newline="") as f:
        return {(r.get("Designator") or "").strip() for r in csv.DictReader(f) if (r.get("Designator") or "").strip()}


def tool_versions(root):
    gowin = os.path.realpath("/opt/gowin/current")
    pins = os.path.join(root, "tools/rp2040-pins.txt")
    pico = ""
    if os.path.exists(pins):
        for l in open(pins):
            if l.startswith("pico-sdk ") and "/" not in l.split()[0]:
                pico = l.split()[2]
    return {"kicad-cli": sh("kicad-cli", "--version") or "unknown", "gowin": os.path.basename(gowin) if os.path.exists(gowin) else "unknown",
            "pico-sdk": pico or "unknown", "rustc": sh("rustc", "--version") or "unknown"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
    ap.add_argument("--out", default="release/rev-a")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root)
    out = os.path.join(root, a.out)
    errs = []

    missing = [s for s, _ in INPUTS + [("hardware/rev2/fab/order_settings.json", "")] if not os.path.exists(os.path.join(root, s))]
    for m in missing:
        errs.append(f"missing input: {m}")
    if errs:
        print("\n".join(errs))
        return 1

    if sh("git", "-C", root, "status", "--porcelain", "--", "hardware/rev2"):
        errs.append("hardware/rev2 has uncommitted changes; commit before packing")
    stock = json.load(open(os.path.join(root, "build/stock.json")))
    for p in stock.get("problems", []):
        errs.append(f"stock check failed: {p}")
    b = bom_designators(os.path.join(root, "hardware/rev2/fab/bom_jlc.csv"))
    c = cpl_designators(os.path.join(root, "hardware/rev2/fab/cpl_jlc.csv"))
    if b != c:
        errs.append(f"CPL/BOM designator mismatch: only in BOM {sorted(b - c)}; only in CPL {sorted(c - b)}")
    if errs:
        print("\n".join(errs))
        return 1

    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    for src, name in INPUTS:
        shutil.copy2(os.path.join(root, src), os.path.join(out, name))
    s = json.load(open(os.path.join(root, "hardware/rev2/fab/order_settings.json")))
    with open(os.path.join(out, "ORDER_SETTINGS.md"), "w") as f:
        f.write("# JLC order settings (from hardware/rev2/fab/order_settings.json)\n\n")
        for k, v in s.items():
            if k == "order_remarks":
                continue
            f.write(f"- {k}: {v}\n")
        if s.get("order_remarks"):
            f.write("\n## Order remarks (paste into the JLC order remark field)\n\n")
            for r in s["order_remarks"]:
                f.write(f"- {r}\n")
        f.write("\nOWNER-GATED: this pack is not an order. Place the order yourself after re-running the stock check.\n")
    commit = sh("git", "-C", root, "rev-parse", "HEAD")
    tv = tool_versions(root)
    with open(os.path.join(out, "MANIFEST.md"), "w") as f:
        f.write(f"# rev A release manifest\n\nGit commit: `{commit}`\n\n## Tools\n\n")
        for k, v in tv.items():
            f.write(f"- {k}: {v}\n")
        f.write("\n## Files (sha256)\n\n")
        for name in sorted(os.listdir(out)):
            if name != "MANIFEST.md":
                f.write(f"- `{name}`: `{sha256(os.path.join(out, name))}`\n")
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
