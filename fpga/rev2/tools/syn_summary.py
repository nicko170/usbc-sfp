#!/usr/bin/env python3
# One-line Gowin synthesis summary (Logic = LUT+ALU+SSRAM-equiv, LUT, ALU, RAM16, Register, BSRAM).
# Usage: syn_summary.py <gateware_dir>... MIT License.
import glob, html, os, re, sys
for gw in sys.argv[1:]:
    p = glob.glob(os.path.join(gw, "impl/gwsynthesis/*_syn.rpt.html"))
    if not p:
        log = os.path.join(gw, "impl/gwsynthesis/project.log")
        err = open(log).read() if os.path.exists(log) else ""
        m = re.search(r"ERROR.*", err)
        print(f"{gw}: no report {m.group(0)[:160] if m else ''}"); continue
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", open(p[0], errors="replace").read())))
    t = t[t.rfind("Resource Utilization Summary"):]
    lg = re.search(r"Logic (\d+)\(([^)]*)\) / (\d+)", t)
    rg = re.search(r"Register (\d+) / (\d+)", t)
    bs = re.search(r"BSRAM (\d+) / (\d+)", t)
    print(f"{os.path.basename(os.path.dirname(gw.rstrip('/')))[:44]:44s} logic {lg.group(1):>6s} ({lg.group(2)}) "
          f"reg {rg.group(1):>6s} bsram {bs.group(1) if bs else 0:>3}")
