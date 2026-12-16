"""Read a kicad-cli `kicadsexpr` netlist -> {net_name: {(ref, pin)}} (MIT)."""
from pathlib import Path

import sexp


def read_netlist(path):
    tree = sexp.parse(Path(path).read_text())[0]
    out = {}
    for net in sexp.walk(tree, "net"):
        name = sexp.kid(net, "name")
        if not name:
            continue
        n = str(name[1]).split("/")[-1] if str(name[1]).startswith("/") else str(name[1])
        out.setdefault(n, set()).update(
            (str(sexp.kid(nd, "ref")[1]), str(sexp.kid(nd, "pin")[1])) for nd in sexp.kids(net, "node"))
    return out


def read_components(path):
    """{ref: {"value":..., "footprint":..., "fields": {...}}}"""
    tree = sexp.parse(Path(path).read_text())[0]
    out = {}
    for c in sexp.walk(tree, "comp"):
        ref = str(sexp.kid(c, "ref")[1])
        fl = {}
        fs = sexp.kid(c, "fields")
        if fs:
            for f in sexp.kids(fs, "field"):
                nm = sexp.kid(f, "name")
                fl[str(nm[1])] = str(f[2]) if len(f) > 2 else ""
        props = {str(sexp.kid(p, "name")[1]): str(sexp.kid(p, "value")[1])
                 for p in sexp.kids(c, "property") if sexp.kid(p, "value")}
        fp = sexp.kid(c, "footprint")
        dnp = any(str(sexp.kid(p, "name")[1]) == "dnp" for p in sexp.kids(c, "property"))
        out[ref] = {"value": str(sexp.kid(c, "value")[1]), "footprint": str(fp[1]) if fp else "",
                    "fields": fl, "props": props, "dnp": dnp}
    return out
