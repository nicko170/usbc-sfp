#!/usr/bin/env python3
# Summarize the setup paths of a Gowin timing report (impl/pnr/*.tr): one line per path (slack,
# clock, logic levels, route share, start -> end), worst first; --group: worst slack and path count
# per start/end name prefix (the Migen signal prefix: the block). MIT License.
#
# Usage: timing_paths.py GATEWARE_DIR [--clock sys_clk] [--max-slack 0.5] [--group] [--nodes]

import argparse, glob, os, re, sys
from collections import defaultdict

def parse_paths(tr_path):
    t = open(tr_path, errors="replace").read()
    i = t.find("\n3.3.1 Setup Analysis Report")
    j = t.find("\n3.3.2 Hold Analysis Report", i)
    sec = t[i:j]
    paths, seen = [], set()
    for blk in re.split(r"\n\s*Path\d+\s*\n", sec)[1:]:
        g = lambda k: re.search(rf"{k}\s*:\s*(\S+)", blk)
        if not g("Slack"):
            continue
        p = dict(slack=float(g("Slack").group(1)), frm=g("From").group(1), to=g("To").group(1),
            clk=g("Latch Clk").group(1).split(":")[0],
            levels=int(g("Logic Level").group(1)) if g("Logic Level") else -1)
        m = re.search(r"Arrival Data Path Delay: \(cell: ([\d.]+)[^,]*,\s*route: ([\d.]+)", blk)
        p["cell"], p["route"] = (float(m.group(1)), float(m.group(2))) if m else (0, 0)
        arr = blk[blk.find("Data Arrival Path"):blk.find("Data Required Path")]
        p["nodes"] = [(float(a), int(f), n) for a, f, n in
            re.findall(r"^\s*([\d.]+)\s+[\d.]+\s+tINS\s+\S+\s+(\d+)\s+\S+\s+(\S+)", arr, re.M)]
        key = (p["frm"], p["to"])
        if key not in seen:
            seen.add(key)
            paths.append(p)
    return sorted(paths, key=lambda p: p["slack"])

def prefix(name, n=3):
    return "_".join(re.sub(r"_s\d+$", "", name).split("_")[:n])

def main():
    a = argparse.ArgumentParser()
    a.add_argument("gateware_dir")
    a.add_argument("--clock", default=None)
    a.add_argument("--max-slack", type=float, default=0.5)
    a.add_argument("--group", action="store_true")
    a.add_argument("--nodes", action="store_true", help="print the LUT chain of each path")
    a.add_argument("--depth", type=int, default=3, help="name prefix words for --group")
    args = a.parse_args()
    tr = (glob.glob(os.path.join(args.gateware_dir, "impl/pnr/*.tr")) or [args.gateware_dir])[0]
    paths = [p for p in parse_paths(tr) if p["slack"] <= args.max_slack and
        (args.clock is None or p["clk"] == args.clock)]
    if args.group:
        g = defaultdict(list)
        for p in paths:
            g[(p["clk"], prefix(p["frm"], args.depth), prefix(p["to"], args.depth))].append(p["slack"])
        for (clk, f, t), s in sorted(g.items(), key=lambda kv: min(kv[1])):
            print(f"{min(s):7.3f} {len(s):4d}  {clk:11s} {f} -> {t}")
        return
    for p in paths:
        print(f"{p['slack']:7.3f} {p['clk']:11s} L{p['levels']:<2d} route {p['route']:.2f} "
              f"{p['frm']} -> {p['to']}")
        if args.nodes:
            for at, fan, n in p["nodes"]:
                print(f"            {at:6.3f} fo{fan:<4d} {n}")

if __name__ == "__main__":
    main()
