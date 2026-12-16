#!/usr/bin/env python3
# Gowin resource/timing budget check of a LiteX gateware directory (impl/gwsynthesis, impl/pnr).
# P&R numbers take precedence over synthesis numbers. Logic = LUT + ALU + ROM16 + 6 x SSRAM (the
# Gowin "Logic" total the device limit applies to).
# Usage: gowin_budget.py <gateware_dir> [--max-logic 13500] [--max-bsram 35]: exit 0 on pass, 1 with
# the violations listed. MIT License.
import argparse, glob, html, os, re, sys
from dataclasses import dataclass, field, replace

@dataclass
class ClockResult:
    name: str
    constraint_mhz: float
    fmax_mhz: float
    setup_slack_ns: float
    hold_slack_ns: float

@dataclass
class GowinResult:
    lut: int = 0
    alu: int = 0
    ssram: int = 0
    rom16: int = 0
    logic: int = 0
    bsram: int = 0
    registers: int = 0
    clocks: list = field(default_factory=list)
    source: str = ""

def _text(path):
    t = open(path, errors="replace").read()
    if path.endswith(".html"):
        t = html.unescape(re.sub(r"<[^>]+>", "|", t))
        t = re.sub(r"\|[\s|]*\|", "|", t)
    return re.sub(r"[ \t]+", " ", t)

def _parse_syn(path, r):
    t = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", open(path, errors="replace").read())))
    t = t[t.rfind("Resource Utilization Summary"):]
    m = re.search(r"Logic (\d+)\(([^)]*)\)", t)
    r.logic = int(m.group(1))
    parts = dict((k, int(v)) for v, k in re.findall(r"(\d+) (LUT|ALU|RAM16|ROM16)", m.group(2)))
    r.lut, r.alu, r.ssram, r.rom16 = (parts.get(k, 0) for k in ("LUT", "ALU", "RAM16", "ROM16"))
    m = re.search(r"Register (\d+)", t)
    r.registers = int(m.group(1)) if m else 0
    m = re.search(r"BSRAM (\d+)", t)
    r.bsram = int(m.group(1)) if m else 0
    r.source = "synthesis"

def _parse_pnr(path, r):
    t = _text(path)
    m = re.search(r"Logic \| (\d+)/\d+", t)
    r.logic = int(m.group(1))
    m = re.search(r"--LUT,ALU,ROM16 \| \d+\((\d+) LUT, (\d+) ALU, (\d+) ROM16\)", t)
    r.lut, r.alu, r.rom16 = (int(x) for x in m.groups())
    m = re.search(r"--SSRAM\(RAM16\) \| (\d+)", t)
    r.ssram = int(m.group(1)) if m else 0
    m = re.search(r"Register \| (\d+)/", t)
    r.registers = int(m.group(1))
    m = re.search(r"BSRAM \| (\d+)/", t)
    r.bsram = int(m.group(1)) if m else 0
    r.source = "pnr"

def _parse_timing(path):
    t = _text(path)
    clocks = {}
    s = t[t.find("Max Frequency Summary"):t.find("Total Negative Slack Summary")]
    for name, cons, fmax in re.findall(r"\|\d+\|([^|\s]+)\|([\d.]+)\(MHz\)\|([\d.]+)\(MHz\)", s):
        cons, fmax = float(cons), float(fmax)
        clocks[name] = ClockResult(name, cons, fmax, 1e3/cons - 1e3/fmax, float("inf"))
    # Worst slacks from the path tables (setup: also from fmax; hold: listed paths only).
    for kind, start, end in [("setup", "Setup Paths Table", "Hold Paths Table"),
                             ("hold", "Hold Paths Table", "Timing Report By Analysis Type")]:
        i = t.find(start)
        j = t.find(end, i + 1)
        sec = t[i:j if j > 0 else None]
        for slack, to_clk in re.findall(r"\|\d+\|(-?[\d.]+)\|[^|]+\|[^|]+\|[^|]+\|([^|]+)\|", sec):
            c = clocks.get(to_clk.split(":")[0].strip())
            if c is None:
                continue
            if kind == "setup":
                c.setup_slack_ns = min(c.setup_slack_ns, float(slack))
            else:
                c.hold_slack_ns = min(c.hold_slack_ns, float(slack))
    # TNS summary: a negative TNS means a failing endpoint even if not in the listed paths.
    s = t[t.find("Total Negative Slack Summary"):t.find("Timing Details")]
    for name, kind, tns in re.findall(r"\|([^|\s]+)\|(Setup|Hold)\|(-?[\d.]+)\|", s):
        c = clocks.get(name)
        if c and float(tns) < 0:
            if kind == "Setup":
                c.setup_slack_ns = min(c.setup_slack_ns, float(tns))
            else:
                c.hold_slack_ns = min(c.hold_slack_ns, float(tns))
    return list(clocks.values())

def parse_gowin_reports(gateware_dir):
    r = GowinResult()
    syn = sorted(glob.glob(os.path.join(gateware_dir, "impl/gwsynthesis/*_syn.rpt.html")))
    pnr = sorted(glob.glob(os.path.join(gateware_dir, "impl/pnr/*.rpt.txt")))
    tim = sorted(glob.glob(os.path.join(gateware_dir, "impl/pnr/*_tr_content.html")))
    if not (syn or pnr):
        raise FileNotFoundError(f"no Gowin report in {gateware_dir}")
    if syn:
        _parse_syn(syn[0], r)
    if pnr:
        _parse_pnr(pnr[0], r)
    if tim:
        r.clocks = _parse_timing(tim[0])
    # P&R over-constrained (gowin_sweep.overconstrain_sdc): judge fmax against the nominal clocks.
    nom = os.path.join(gateware_dir, "timing_nominal.json")
    if os.path.exists(nom):
        import json
        for name, mhz in json.load(open(nom)).items():
            for i, c in enumerate(r.clocks):
                if c.name == name:
                    r.clocks[i] = replace(c, constraint_mhz=mhz,
                        setup_slack_ns=round(1e3/mhz - 1e3/c.fmax_mhz, 3))
    return r

def check_budget(r, max_logic=13500, max_bsram=35):
    v = []
    if r.logic > max_logic:
        v.append(f"logic {r.logic} > {max_logic}")
    if r.bsram > max_bsram:
        v.append(f"bsram {r.bsram} > {max_bsram}")
    if r.source != "pnr":
        v.append("no P&R report (timing unchecked)")
    for c in r.clocks:
        if c.setup_slack_ns < 0:
            v.append(f"clock {c.name}: setup slack {c.setup_slack_ns:.3f} ns (fmax {c.fmax_mhz} MHz < {c.constraint_mhz} MHz)")
        if c.hold_slack_ns < 0:
            v.append(f"clock {c.name}: hold slack {c.hold_slack_ns:.3f} ns")
    return v

MIN_SLACK_NS  = 0.3   # Robust-timing margin (docs/TIMING.md): setup slack >= 0.3 ns ...
MIN_HEADROOM  = 0.03  # ... or fmax >= 1.03 x constraint, on every clock of every sweep run.

def check_margin(r, min_slack_ns=MIN_SLACK_NS, min_headroom=MIN_HEADROOM, clocks=None):
    """Robust-timing margin: each (listed) clock needs setup slack >= min_slack_ns or fmax headroom
    >= min_headroom. Returns the violations (empty list: pass)."""
    v = []
    for c in r.clocks:
        if clocks is not None and c.name not in clocks:
            continue
        headroom = c.fmax_mhz/c.constraint_mhz - 1
        if c.setup_slack_ns < min_slack_ns and headroom < min_headroom:
            v.append(f"clock {c.name}: margin {c.setup_slack_ns:+.3f} ns / {100*headroom:+.2f} % "
                     f"(need >= {min_slack_ns} ns or >= {100*min_headroom:.0f} %)")
    return v

def main():
    p = argparse.ArgumentParser()
    p.add_argument("gateware_dir")
    p.add_argument("--max-logic", type=int, default=13500)
    p.add_argument("--max-bsram", type=int, default=35)
    p.add_argument("--margin", action="store_true",
        help="Also require the robust-timing margin (check_margin) on every clock.")
    a = p.parse_args()
    r = parse_gowin_reports(a.gateware_dir)
    print(f"{r.source}: logic {r.logic} ({r.lut} LUT, {r.alu} ALU, {r.ssram} SSRAM) registers "
          f"{r.registers} bsram {r.bsram}")
    for c in r.clocks:
        hold = "-" if c.hold_slack_ns == float("inf") else f"{c.hold_slack_ns:.3f}"
        print(f"  {c.name:12s} {c.constraint_mhz:8.3f} MHz fmax {c.fmax_mhz:8.3f} setup {c.setup_slack_ns:7.3f} hold {hold}")
    v = check_budget(r, a.max_logic, a.max_bsram)
    if a.margin:
        v += check_margin(r)
    for x in v:
        print("VIOLATION:", x)
    sys.exit(1 if v else 0)

if __name__ == "__main__":
    main()
