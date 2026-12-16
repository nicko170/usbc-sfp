"""Normalised kicad-cli netlist (MIT).

Presentation (coordinates, wires, labels, power symbols, sheet sizes) must never change the
electrical design. This reduces a `kicadsexpr` netlist to what the PCB and BOM depend on:
components (refdes, value, footprint, every field/property, library source, symbol and sheet
UUIDs -- the PCB's footprint paths) and nets (name, class, every node with pin function/type).
Dropped: the export date, the source file path and the per-sheet title blocks.
"""
import json
import subprocess
import sys
from pathlib import Path

HW = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HW / "scripts"))
import sexp  # noqa: E402

BASELINE = HW / "tests" / "fixtures" / "netlist_baseline.json"


def _s(node, key):
    k = sexp.kid(node, key)
    return str(k[1]) if k and len(k) > 1 else ""


def normalise(text):
    tree = sexp.parse(text)[0]
    comps = {}
    for c in sexp.walk(tree, "comp"):
        ref = _s(c, "ref")
        fs = sexp.kid(c, "fields")
        fields = {}
        if fs:
            for f in sexp.kids(fs, "field"):
                fields[_s(f, "name")] = str(f[2]) if len(f) > 2 else ""
        props = {_s(p, "name"): _s(p, "value") for p in sexp.kids(c, "property")}
        lib = sexp.kid(c, "libsource")
        sp = sexp.kid(c, "sheetpath")
        comps[ref] = {
            "value": _s(c, "value"), "footprint": _s(c, "footprint"), "datasheet": _s(c, "datasheet"),
            "description": _s(c, "description"), "fields": fields, "props": props,
            "lib": [_s(lib, "lib"), _s(lib, "part")] if lib else None,
            "sheet": [_s(sp, "names"), _s(sp, "tstamps")] if sp else None,
            "tstamps": " ".join(map(str, sexp.kid(c, "tstamps")[1:])) if sexp.kid(c, "tstamps") else "",
        }
    nets = {}
    for n in sexp.walk(tree, "net"):
        name = _s(n, "name")
        if not name:
            continue
        nodes = sorted([_s(d, "ref"), _s(d, "pin"), _s(d, "pinfunction"), _s(d, "pintype")]
                       for d in sexp.kids(n, "node"))
        nets[name] = {"class": _s(n, "class"), "nodes": nodes}
    return {"components": comps, "nets": nets}


def export(sch=HW / "opensfp_rev2.kicad_sch", out=None):
    import tempfile
    out = Path(out or Path(tempfile.mkdtemp(prefix="netnorm-")) / "netnorm.net")
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out), str(sch)],
                   check=True, capture_output=True)
    return normalise(out.read_text())


def diff(a, b, limit=20):
    """Human-readable differences between two normalised netlists."""
    out = []
    for kind in ("components", "nets"):
        ka, kb = set(a[kind]), set(b[kind])
        out += [f"{kind}: missing {k}" for k in sorted(ka - kb)]
        out += [f"{kind}: extra {k}" for k in sorted(kb - ka)]
        out += [f"{kind}: changed {k}: {a[kind][k]} -> {b[kind][k]}" for k in sorted(ka & kb)
                if a[kind][k] != b[kind][k]]
    return out[:limit]


if __name__ == "__main__":
    if sys.argv[1:] == ["--baseline"]:
        BASELINE.write_text(json.dumps(export(), indent=1, sort_keys=True) + "\n")
        print("wrote", BASELINE)
    else:
        d = diff(json.loads(BASELINE.read_text()), export())
        print("\n".join(d) or "netlist identical to baseline")
        sys.exit(1 if d else 0)
