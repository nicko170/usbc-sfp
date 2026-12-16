"""Test helper: the declared model of one or all sheets, plus the kicad-cli netlist of the
built schematic (MIT)."""
import subprocess
import sys
from functools import lru_cache
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "sch"), str(HW / "sch" / "sheets"), str(HW / "scripts")]


class Nets:
    def __init__(self, parts):
        self.parts = parts
        self.by_net = {}
        for p in parts:
            for pin, n in p.pins.items():
                self.by_net.setdefault(n, []).append((p, pin))

    def parts_on(self, net):
        return [p for p, _ in self.by_net.get(net, [])]

    def ball_nets(self, ref):
        out = {}
        for p in self.parts:
            if p.ref == ref:
                out.update(p.pins)
        return out

    def part(self, ref):
        return [p for p in self.parts if p.ref == ref][0]


@lru_cache(None)
def _sheets():
    import build_sch
    return tuple(build_sch.load_sheets())


def sheet_nets(name):
    return Nets([p for s in _sheets() if s.name == name for p in s.parts])


def full_netlist():
    """Declared model of all sheets, cross-checked against kicad-cli's netlist of the built schematic."""
    import build_sch
    from kinetlist import read_netlist
    sheets = build_sch.main()
    out = HW / "generated" / "opensfp_rev2.net"
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out),
                    str(HW / "opensfp_rev2.kicad_sch")], check=True, capture_output=True)
    got = {n: m for n, m in read_netlist(out).items() if not n.startswith("unconnected-")}
    from netlist_model import merged_nets
    want = merged_nets(sheets)
    assert got == want, f"schematic != model: {sorted(set(got) ^ set(want))[:10]}"
    return Nets([p for s in sheets for p in s.parts])
