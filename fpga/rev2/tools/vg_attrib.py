#!/usr/bin/env python3
# Per-block logic attribution of a Gowin synthesized netlist (impl/gwsynthesis/*.vg) of a flat LiteX
# design: every LUT/ALU/SSRAM is attributed to the Migen signal name it drives (Gowin names cells
# after their output net); anonymous cells (n1234_s5) inherit the names of the cells they feed
# (fanout majority, iterated). Names are bucketed by the given prefixes (longest match), else by the
# first N underscore tokens. Logic: LUT1-4/ALU = 1, RAM16SDP4/2/1 = 6 (SSRAM), MUX2_* = 0.
# Usage: vg_attrib.py <gateware_dir|netlist.vg> [--depth N] [--prefix p1 p2 ...] [--top K]
# MIT License.
import argparse, collections, glob, os, re, sys

COST = {"LUT1": 1, "LUT2": 1, "LUT3": 1, "LUT4": 1, "ALU": 1, "RAM16SDP4": 6, "RAM16SDP2": 6,
        "RAM16SDP1": 6, "ROM16": 1}
OUTS = {"F", "SUM", "COUT", "Q", "O", "DO", "DOUT"}

def parse(path):
    txt = open(path).read()
    cells = []
    for m in re.finditer(r"^\s+([A-Z][A-Z0-9_]*)\s+(\S+)\s*\((.*?)\);", txt, re.S | re.M):
        typ, name, body = m.groups()
        if typ in ("wire", "input", "output", "module", "assign"):
            continue
        pins = {}
        for p in re.finditer(r"\.(\w+)\(([^()]*)\)", body):
            pins[p.group(1)] = p.group(2).strip()
        cells.append((typ, name, pins))
    return cells

def busname(net):
    return re.sub(r"\[\d+\]$", "", net.strip("\\ "))

ANON = re.compile(r"^(n\d+|\w*?_\d+_\d+)$")
def cell_name(name):
    n = re.sub(r"_s\d+$", "", name.strip("\\ "))
    n = re.sub(r"(_\d+)+$", "", n)
    return None if re.match(r"^n\d*$", n) or n == "" else n

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("path")
    ap.add_argument("--depth", type=int, default=2)
    ap.add_argument("--prefix", nargs="*", default=[])
    ap.add_argument("--top", type=int, default=60)
    a = ap.parse_args()
    path = a.path
    if os.path.isdir(path):
        path = glob.glob(os.path.join(path, "impl/gwsynthesis/*.vg"))[0]
    cells = parse(path)
    drv = {}
    loads = collections.defaultdict(list)
    for i, (typ, name, pins) in enumerate(cells):
        for p, net in pins.items():
            if p in OUTS:
                drv[net] = i
            else:
                loads[net].append(i)
    label = [cell_name(n) for _, n, _ in cells]
    # Anonymous cells: majority label of their sinks, iterated.
    for _ in range(30):
        changed = False
        for i, (typ, name, pins) in enumerate(cells):
            if label[i] is not None:
                continue
            votes = collections.Counter()
            for p, net in pins.items():
                if p in OUTS:
                    for j in loads.get(net, []):
                        if label[j] is not None:
                            votes[label[j]] += 1
            if votes:
                label[i] = votes.most_common(1)[0][0]
                changed = True
        if not changed:
            break
    prefixes = sorted(a.prefix, key=len, reverse=True)
    def bucket(l):
        if l is None:
            return "?"
        for p in prefixes:
            if l.startswith(p):
                return p
        return "_".join(l.split("_")[:a.depth])
    tot = collections.Counter(); regs = collections.Counter()
    for i, (typ, name, pins) in enumerate(cells):
        b = bucket(label[i])
        tot[b] += COST.get(typ, 0)
        if typ.startswith("DFF"):
            regs[b] += 1
    s = sum(tot.values())
    print(f"total logic {s}")
    for b, v in tot.most_common(a.top):
        print(f"{v:7d} {100*v/s:5.1f}%  reg {regs[b]:6d}  {b}")

if __name__ == "__main__":
    main()
