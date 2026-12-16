"""Task 1: project scaffold. References: JLC PCB capabilities page (6-layer column),
https://jlcpcb.com/capabilities/pcb-capabilities (accessed 2026-12-16)."""
import json
import re
from pathlib import Path

import sexp
from conftest import HW


def _libs(path):
    tree = sexp.parse(path.read_text())[0]
    return {sexp.kid(l, "name")[1]: sexp.kid(l, "uri")[1] for l in sexp.kids(tree, "lib")}


def test_lib_tables_resolve():
    sym = _libs(HW / "sym-lib-table")
    fp = _libs(HW / "fp-lib-table")
    assert sym["gw5at"] == "${KIPRJMOD}/lib/gw5at.kicad_sym"
    assert sym["usbc_sfp"] == "${KIPRJMOD}/lib/usbc_sfp.kicad_sym"
    assert fp["usbc_sfp"] == "${KIPRJMOD}/lib/usbc_sfp.pretty"
    for uri in list(sym.values()) + list(fp.values()):
        path = uri.replace("${KIPRJMOD}/", str(HW) + "/").replace(
            "${KICAD9_SYMBOL_DIR}", "/usr/share/kicad/symbols")
        assert Path(path).exists(), uri


def _mm(v):
    m = re.fullmatch(r"(-?[0-9.]+)mm", v)
    assert m, v
    return float(m.group(1))


def _rules():
    tree = sexp.parse((HW / "opensfp_rev2.kicad_dru").read_text())
    out = []
    for r in tree:
        if isinstance(r, list) and r[0] == "rule":
            cond = sexp.kid(r, "condition")
            for c in sexp.kids(r, "constraint"):
                mn = sexp.kid(c, "min")
                out.append((c[1], cond[1] if cond else "", _mm(mn[1]) if mn else None))
    return out


def _min(kind, cond_pred=lambda c: True):
    vals = [v for k, c, v in _rules() if k == kind and cond_pred(c) and v is not None]
    assert vals, f"no {kind} rule"
    return min(vals)


def test_dru_has_jlc_6l_rules():
    txt = (HW / "opensfp_rev2.kicad_dru").read_text()
    assert "jlcpcb.com/capabilities/pcb-capabilities" in txt and "accessed" in txt
    assert _min("hole_size") >= 0.15
    assert _min("annular_width") >= 0.05
    outside = lambda c: "BGA_FANOUT" not in c or c.lstrip().startswith("!")
    inside = lambda c: "BGA_FANOUT" in c and not c.lstrip().startswith("!")
    assert _min("track_width", outside) >= 0.09
    assert _min("track_width", inside) >= 0.075
    assert _min("clearance", outside) >= 0.09
    assert _min("clearance", inside) >= 0.075
    assert _min("hole_to_hole") >= 0.25
    assert _min("edge_clearance") >= 0.3
    # every unconditional rule must hold at the strict (outside) value
    for kind, cond, v in _rules():
        if kind in ("track_width", "clearance") and not cond:
            assert v >= 0.09, (kind, v)


def test_netclasses():
    pro = json.loads((HW / "opensfp_rev2.kicad_pro").read_text())
    names = {c["name"] for c in pro["net_settings"]["classes"]}
    for n in ("USB_SS", "USB2", "SFP_HS", "REFCLK", "PWR", "Default"):
        assert n in names, n
    pats = {p["netclass"] for p in pro["net_settings"]["netclass_patterns"]}
    assert {"USB_SS", "USB2", "SFP_HS", "REFCLK", "PWR"} <= pats


def test_dru_parsed_by_kicad(tmp_path):
    """KiCad silently ignores a malformed .kicad_dru, so prove our rules fire:
    a synthetic board with a 0.24 mm via (annular 0.045) must be flagged by rule name."""
    import shutil
    import pcbnew
    from conftest import kicad_cli
    b = pcbnew.BOARD()
    mm = pcbnew.FromMM
    pts = [(0, 0), (20, 0), (20, 20), (0, 20)]
    for i in range(4):
        s = pcbnew.PCB_SHAPE(b)
        s.SetShape(pcbnew.SHAPE_T_SEGMENT)
        s.SetLayer(pcbnew.Edge_Cuts)
        s.SetStart(pcbnew.VECTOR2I(mm(pts[i][0]), mm(pts[i][1])))
        s.SetEnd(pcbnew.VECTOR2I(mm(pts[(i + 1) % 4][0]), mm(pts[(i + 1) % 4][1])))
        b.Add(s)
    v = pcbnew.PCB_VIA(b)
    v.SetPosition(pcbnew.VECTOR2I(mm(10), mm(10)))
    v.SetWidth(mm(0.24))
    v.SetDrill(mm(0.15))
    b.Add(v)
    pcbnew.SaveBoard(str(tmp_path / "t.kicad_pcb"), b)
    shutil.copy(HW / "opensfp_rev2.kicad_dru", tmp_path / "t.kicad_dru")
    shutil.copy(HW / "opensfp_rev2.kicad_pro", tmp_path / "t.kicad_pro")
    kicad_cli("pcb", "drc", "--format", "json", "-o", tmp_path / "r.json", tmp_path / "t.kicad_pcb")
    rep = json.loads((tmp_path / "r.json").read_text())
    assert any("JLC via annular ring" in x["description"] for x in rep["violations"])
