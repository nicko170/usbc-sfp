#!/usr/bin/env python3
# Gowin P&R sweep of one synthesized netlist: robust-timing check (docs/TIMING.md).
#
# Gowin P&R has no seed; the run-to-run variation comes from the placer/router algorithms
# (place_option 0..4, route_option 0..2) and option switches. This tool synthesizes the LiteX
# gateware directory (each run directory synthesizes the same Verilog: deterministic) and runs P&R
# under each option set (at most --jobs concurrent gw_sh), and checks every run against the budget
# (gowin_budget.check_budget) and the robust margin (gowin_budget.check_margin: setup slack
# >= 0.3 ns or fmax >= 1.03 x constraint on every clock).
#
# Usage: gowin_sweep.py GATEWARE_DIR [--sets p3r2,p4r2,...] [--jobs 3] [--out DIR] [--no-margin]
#   set names: p<place>r<route>[+opt=val...], ex: p3r2, p1r1+timing_driven=0
# Exit 0 if every run passes. Prints a Markdown table (also written to DIR/sweep.md).
# MIT License.

import argparse, glob, os, re, shutil, subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from gowin_budget import parse_gowin_reports, check_budget, check_margin

GOWIN_HOME = os.environ.get("GOWIN_HOME", "/opt/gowin/current")

# Representative subset run by `make check` (place/route algorithm corners) and the full sweep.
CHECK_SETS = ["p3r2", "p0r0", "p1r1", "p4r2", "p2r1", "p3r1"]
FULL_SETS  = [f"p{p}r{r}" for p in range(5) for r in range(3)]

# Extra timing report: the worst 300 distinct-endpoint setup paths per clock (tools/timing_paths.py).
REPORT_CLOCKS = ["sys_clk", "eth_tx_clk", "eth_rx_clk", "tx_clk", "rx_clk"]

def add_timing_reports(sdc_path):
    s = open(sdc_path).read()
    if "report_timing -setup -from_clock" in s:
        return
    clocks = set(re.findall(r"-name (\S+)", s))
    lines = [f"report_timing -setup -from_clock [get_clocks {{{c}}}] -to_clock [get_clocks {{{c}}}] "
             f"-max_paths 300 -max_common_paths 1" for c in REPORT_CLOCKS if c in clocks]
    open(sdc_path, "w").write(s.rstrip("\n") + "\n" + "\n".join(lines) + "\n")

# P&R target of the builds (docs/TIMING.md): Gowin's timing-driven P&R stops improving once the
# constraints are met (every run of the product lands at +0.00-0.10 ns on its critical clocks, any
# option set), so margin only comes from a P&R target above the nominal clocks: sys/eth periods
# / PNR_OVERCONSTRAIN in the SDC given to P&R, fmax/slack judged against the nominal clocks
# (timing_nominal.json, gowin_budget). Not a false path or multicycle: every path is still timed.
PNR_OVERCONSTRAIN = 1.04

def overconstrain_gateware(gateware_dir, factor=PNR_OVERCONSTRAIN):
    """Over-constrain the freshly generated SDC of a gateware directory (stale nominal file
    removed first); factor <= 1: nominal constraints."""
    jpath = os.path.join(gateware_dir, "timing_nominal.json")
    if os.path.exists(jpath):
        os.remove(jpath)
    if factor > 1:
        overconstrain_sdc(glob.glob(os.path.join(gateware_dir, "*.sdc"))[0], factor)

# Fabric clocks given the P&R target: sys and the Ethernet lane clocks (eth_tx/eth_rx; eth2_/eth3_
# in the PRBS bring-up image). The USB lane clocks (tx/rx) and clk_fabric keep large margins.
OVERCONSTRAIN_CLOCKS = r"sys_clk|eth\d*_(tx|rx)_clk"

def overconstrain_sdc(sdc_path, factor, clocks=OVERCONSTRAIN_CLOCKS):
    """P&R target above the nominal clocks: periods of the listed clocks / factor (generated
    clocks: nearest multiply_by/divide_by <= 64). Writes timing_nominal.json (clock -> nominal MHz)
    next to the SDC, used by gowin_budget to judge fmax against the nominal clocks. Idempotent."""
    if not isinstance(clocks, str): # Clock names list, or a regex.
        clocks = "|".join(re.escape(c) for c in clocks)
    import json
    from fractions import Fraction
    jpath = os.path.join(os.path.dirname(sdc_path), "timing_nominal.json")
    if os.path.exists(jpath):
        return json.load(open(jpath))
    s = open(sdc_path).read()
    nominal = {}
    def per(m):
        name, period = m.group(1), float(m.group(2))
        if not re.fullmatch(clocks, name):
            return m.group(0)
        nominal[name] = round(1e3/period, 3)
        return m.group(0).replace(f"-period {m.group(2)}", f"-period {period/factor:.3f}")
    s = re.sub(r"create_clock -name (\S+) -period ([\d.]+)[^\n]*", per, s)
    def gen(m):
        name, src = m.group(1), m.group(2)
        d, mul = int(m.group(3)), int(m.group(4))
        if not re.fullmatch(clocks, name):
            return m.group(0)
        sp = re.search(rf"create_clock -name \S+ -period ([\d.]+) {re.escape(src)}", s)
        nominal[name] = round(1e3/float(sp.group(1))*mul/d, 3)
        r = (Fraction(mul, d)*Fraction(factor).limit_denominator(1000)).limit_denominator(64)
        return m.group(0).replace(f"-divide_by {d} -multiply_by {mul}",
            f"-divide_by {r.denominator} -multiply_by {r.numerator}")
    s = re.sub(r"create_generated_clock -name (\S+) -source (\S+ \S+) -divide_by (\d+) "
               r"-multiply_by (\d+)[^\n]*", gen, s)
    open(sdc_path, "w").write(s)
    json.dump(nominal, open(jpath, "w"))
    return nominal

def parse_set(name):
    m = re.fullmatch(r"p(\d)r(\d)((?:\+[a-z_]+=[^+]+)*)", name)
    if not m:
        raise ValueError(f"bad option set {name!r} (p<place>r<route>[+opt=val...])")
    opts = {"place_option": m.group(1), "route_option": m.group(2)}
    for kv in filter(None, m.group(3).split("+")):
        k, v = kv.split("=")
        opts[k] = v
    return opts

def set_options(tcl, opts, run):
    for k, v in opts.items():
        tcl, n = re.subn(rf"set_option -{k} \S+", f"set_option -{k} {v}", tcl)
        if not n:
            tcl = tcl.replace("\nset serdes_csr", f"\nset_option -{k} {v}\nset serdes_csr", 1) \
                if "\nset serdes_csr" in tcl else tcl.replace("\nrun all", f"\nset_option -{k} {v}\nrun all")
    return tcl.replace("run all", f"run {run}")

def gw_sh(cwd, tcl_name, log_name):
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen",
        PATH=os.path.join(GOWIN_HOME, "IDE/bin") + ":" + os.environ["PATH"])
    with open(os.path.join(cwd, log_name), "w") as log:
        return subprocess.run(["gw_sh", tcl_name], cwd=cwd, env=env, stdout=log,
            stderr=subprocess.STDOUT).returncode

def prepare(gw):
    """Timing report requests in the SDC. (gw_sh `run pnr` in a non-project run directory runs
    synthesis again, so each run synthesizes its own copy: no shared synthesis step.)"""
    add_timing_reports(glob.glob(os.path.join(gw, "*.sdc"))[0])
    return 0

def pnr(gw, out, name, factor=None):
    d = os.path.join(out, name)
    shutil.rmtree(d, ignore_errors=True)
    os.makedirs(d)
    for f in os.listdir(gw):
        p = os.path.join(gw, f)
        if os.path.isfile(p) and not f.startswith(("gowin", "run")):
            shutil.copy(p, d)
    if factor:
        overconstrain_sdc(glob.glob(os.path.join(d, "*.sdc"))[0], factor)
    tcl = open(os.path.join(gw, "run.tcl")).read()
    # Netlist path in add_file is absolute: P&R reads impl/gwsynthesis of this run directory.
    tcl = set_options(tcl, parse_set(name), "pnr")
    open(os.path.join(d, "run.tcl"), "w").write(tcl)
    t0 = time.time()
    rc = gw_sh(d, "run.tcl", "gowin.log")
    return name, rc, time.time() - t0

def row(name, rc, secs, gw, margin, clocks, max_logic=13500):
    if rc:
        return f"| {name} | P&R failed (rc {rc}) |", [f"{name}: P&R failed"]
    r = parse_gowin_reports(gw)
    v = check_budget(r, max_logic=max_logic) + (check_margin(r) if margin else [])
    by = {c.name: c for c in r.clocks}
    cells = []
    for c in clocks:
        x = by.get(c)
        cells.append("-" if x is None else f"{x.fmax_mhz:.1f} ({x.setup_slack_ns:+.3f})")
    return (f"| {name} | {r.logic} | {r.bsram} | " + " | ".join(cells) +
            f" | {'PASS' if not v else 'FAIL'} | {secs/60:.0f} |"), [f"{name}: {x}" for x in v]

def design_clocks(run_dirs):
    """Clock columns: the usual ones first, then the others reported (bring-up images)."""
    names = []
    for d in run_dirs:
        try:
            names += [c.name for c in parse_gowin_reports(d).clocks]
        except Exception:
            pass
    first = [c for c in ["sys_clk", "eth_tx_clk", "eth_rx_clk", "tx_clk", "rx_clk"] if c in names]
    rest  = sorted(set(names) - set(first) - {"clk_fabric"})
    return first + rest

def main():
    p = argparse.ArgumentParser()
    p.add_argument("gateware_dir", nargs="+",
        help="gateware directories (DIR or DIR@MAX_LOGIC: budget of that design), one job pool")
    p.add_argument("--sets", default=",".join(CHECK_SETS), help="comma list, or 'full'")
    p.add_argument("--jobs", type=int, default=3)
    p.add_argument("--out", default=None, help="one design only; default: GATEWARE_DIR/../sweep")
    p.add_argument("--no-margin", action="store_true", help="budget only (slack >= 0)")
    p.add_argument("--report-only", action="store_true", help="table from existing runs")
    p.add_argument("--overconstrain", type=float, default=None,
        help="P&R target = nominal x F on sys/eth clocks (judged against nominal); the builds "
             "already write over-constrained SDCs (PNR_OVERCONSTRAIN, timing_nominal.json)")
    a = p.parse_args()
    designs = []
    for arg in a.gateware_dir:
        d, _, ml = arg.partition("@")
        gw  = os.path.abspath(d)
        out = os.path.abspath(a.out if (a.out and len(a.gateware_dir) == 1) else
            os.path.join(gw, "..", "sweep"))
        designs.append((gw, out, int(ml) if ml else 13500))
    sets = FULL_SETS if a.sets == "full" else a.sets.split(",")
    for s in sets:
        parse_set(s)
    jobs = [(gw, out, s) for gw, out, _ in designs for s in sets]
    results = {}
    if a.report_only:
        results = {(gw, s): (s, 0, 0.0) for gw, out, s in jobs}
    else:
        for gw, out, _ in designs:
            prepare(gw)
            os.makedirs(out, exist_ok=True)
        def run(job):
            gw, out, s = job
            return (gw, s), pnr(gw, out, s, a.overconstrain)
        with ThreadPoolExecutor(a.jobs) as ex:
            for key, (name, rc, secs) in ex.map(run, jobs):
                results[key] = (name, rc, secs)
                print(f"done {os.path.basename(os.path.dirname(key[0]))} {name} rc={rc} "
                      f"{secs/60:.1f} min", flush=True)
    viol = []
    for gw, out, max_logic in designs:
        clocks = design_clocks([os.path.join(out, s) for s in sets])
        lines = [f"{os.path.basename(os.path.dirname(gw))} ({gw})", "",
                 "| Options | Logic | BSRAM | " + " | ".join(f"{c} MHz (slack ns)" for c in clocks) +
                 " | Result | min |", "|" + "---|"*(len(clocks) + 5)]
        for s in sets:
            line, v = row(*results[(gw, s)], os.path.join(out, s), not a.no_margin, clocks,
                max_logic)
            lines.append(line)
            viol += [f"{os.path.basename(os.path.dirname(gw))}: {x}" for x in v]
        table = "\n".join(lines)
        open(os.path.join(out, "sweep.md"), "w").write(table + "\n")
        print(table + "\n")
    for v in viol:
        print("VIOLATION:", v)
    sys.exit(1 if viol else 0)

if __name__ == "__main__":
    main()
