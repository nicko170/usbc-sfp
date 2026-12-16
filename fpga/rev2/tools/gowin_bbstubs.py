#!/usr/bin/env python3
# Blackbox stubs (with ports) for Gowin hard blocks instantiated in LiteX Verilog whose Yosys
# cells_xtra_gw5a.v models have no ports (GTR12_*): ports and directions are read from LiteX's
# instance sections ("// Inputs." / "// Outputs." / "// InOuts."), widths over-sized (512 bits,
# Yosys trims them to the connected widths). synth_gowin re-reads its own port-less models, so the
# instances are renamed BB_<module> in a copy of the Verilog (out_verilog) and stubbed under that name.
# keep: the quads are the design outputs (estimate tops have no other I/O), never trimmed.
# Usage: gowin_bbstubs.py <in.v> <out.v> <stubs.v>. MIT License.
import re
import sys
from collections import defaultdict

MODULES = re.compile(r"^(GTR12_\w+)\s*(?:#\s*\((.*?)\)\s*)?\w+\s*\(", re.M | re.S)

def main(verilog, out_verilog, out):
    text  = open(verilog).read()
    ports = defaultdict(dict)
    params = defaultdict(set)
    for m in MODULES.finditer(text):
        name  = m.group(1)
        params[name] |= set(re.findall(r"\.(\w+)\s*\(", m.group(2) or ""))
        body  = text[m.end():text.index(");", m.end())]
        dirn  = "input"
        for line in body.splitlines():
            line = line.strip()
            if line.startswith("// Inputs"):  dirn = "input"
            if line.startswith("// Outputs"): dirn = "output"
            if line.startswith("// InOuts"):  dirn = "inout"
            p = re.match(r"\.(\w+)\s*\(", line)
            if p:
                ports[name][p.group(1)] = dirn
    with open(out, "w") as f:
        for name, ps in sorted(ports.items()):
            decl = ",\n    ".join(f"{d} [511:0] {p}" for p, d in sorted(ps.items()))
            prm  = "".join(f"    parameter {p} = 0;\n" for p in sorted(params[name]))
            f.write(f"(* blackbox, keep *)\nmodule BB_{name}(\n    {decl}\n);\n{prm}endmodule\n\n")
    with open(out_verilog, "w") as f:
        f.write(MODULES.sub(lambda m: "BB_" + m.group(0), text))

if __name__ == "__main__":
    main(*sys.argv[1:4])
