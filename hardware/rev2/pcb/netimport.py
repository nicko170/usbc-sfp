"""Load the kicad-cli netlist into a pcbnew BOARD: one footprint per schematic symbol, with the
symbol path, fields, DNP/BOM attributes and pad nets KiCad's schematic-parity check compares (MIT).

This is what pcbnew's "Update PCB from Schematic" does; doing it here keeps the board generated.
"""
import subprocess
import sys
from pathlib import Path

import pcbnew

HW = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HW / "scripts")]
import sexp  # noqa: E402

KICAD_FP = Path("/usr/share/kicad/footprints")
SKIP_FIELDS = {"Footprint", "Datasheet", "Description", "Sheetname", "Sheetfile", "ki_keywords", "ki_fp_filters",
               "dnp", "exclude_from_bom", "exclude_from_board"}


def export_netlist(out=HW / "generated" / "opensfp_rev2.net"):
    out.parent.mkdir(exist_ok=True)
    subprocess.run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(out),
                    str(HW / "opensfp_rev2.kicad_sch")], check=True, capture_output=True)
    return out


def _s(node, key):
    k = sexp.kid(node, key)
    return str(k[1]) if k and len(k) > 1 else ""


def read(path):
    """-> (comps {ref: dict}, nets {name: [(ref, pin)]})"""
    tree = sexp.parse(Path(path).read_text())[0]
    comps = {}
    for c in sexp.walk(tree, "comp"):
        ref = _s(c, "ref")
        props = {}
        flags = set()
        for p in sexp.kids(c, "property"):
            nm = _s(p, "name")
            if sexp.kid(p, "value"):
                props[nm] = _s(p, "value")
            else:
                flags.add(nm)
        sp = sexp.kid(c, "sheetpath")
        tst = _s(sp, "tstamps") if sp else "/"
        comps[ref] = dict(value=_s(c, "value"), footprint=_s(c, "footprint"), props=props, flags=flags,
                          path=tst + _s(c, "tstamps"), datasheet=_s(c, "datasheet"),
                          description=_s(c, "description"))
    nets = {}
    for n in sexp.walk(tree, "net"):
        name = _s(n, "name")
        nets[name] = [(_s(nd, "ref"), _s(nd, "pin")) for nd in sexp.kids(n, "node")]
    return comps, nets


def load_footprint(fpid):
    lib, name = fpid.split(":")
    base = HW / "lib" / f"{lib}.pretty" if lib == "usbc_sfp" else KICAD_FP / f"{lib}.pretty"
    fp = pcbnew.FootprintLoad(str(base), name)
    if fp is None:
        raise FileNotFoundError(fpid)
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def populate(board, netlist):
    """Add every footprint of the netlist to `board` (at the origin) and assign pad nets."""
    comps, nets = read(netlist)
    pad_net = {}
    for name, nodes in nets.items():
        for ref, pin in nodes:
            pad_net[(ref, pin)] = name
    netinfo = {}
    for name in nets:
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        netinfo[name] = ni
    out = {}
    for ref, c in sorted(comps.items()):
        fp = load_footprint(c["footprint"])
        fp.SetReference(ref)
        fp.SetValue(c["value"])
        fp.SetPath(pcbnew.KIID_PATH(c["path"]))
        for k, v in c["props"].items():
            if k in SKIP_FIELDS:
                continue
            fp.SetField(k, v)
            f = fp.GetFieldByName(k)
            if f:
                f.SetVisible(False)
        if c["datasheet"]:
            fp.SetField("Datasheet", c["datasheet"])
            fp.GetFieldByName("Datasheet").SetVisible(False)
        if c["description"]:
            fp.SetField("Description", c["description"])
            fp.GetFieldByName("Description").SetVisible(False)
        fp.SetSheetname(c["props"].get("Sheetname", ""))
        fp.SetSheetfile(c["props"].get("Sheetfile", ""))
        fp.SetDNP("dnp" in c["flags"])
        fp.SetExcludedFromBOM("exclude_from_bom" in c["flags"])
        for pad in fp.Pads():
            n = pad_net.get((ref, pad.GetNumber()))
            if n:
                pad.SetNet(netinfo[n])
        board.Add(fp)
        out[ref] = fp
    return out, nets
