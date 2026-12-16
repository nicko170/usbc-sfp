#!/usr/bin/env python3
"""Consistency check for the rev2 KiCad library.  Run with the system python
that ships KiCad's `pcbnew` module:

    python3 hardware/rev2/lib/check_lib.py

For every symbol in gw5at.kicad_sym and usbc_sfp.kicad_sym:
  * KiCad itself must parse the library (kicad-cli sym export svg),
  * the Footprint field must resolve to a footprint that pcbnew can load,
  * the set of symbol pin numbers must equal the set of footprint pad numbers,
  * LCSC / MPN / Manufacturer / Datasheet fields must be filled in,
  * pin names must match the datasheet table in parts.py (FPGA: the generated
    pinout CSV, which itself is parsed from Gowin UG1224E).
Extra geometry checks:
  * FPGA footprint = 132 balls on the UG983E MG132 pattern, 0.5 mm pitch,
  * SFP connector + cage footprints (shared origin) == KiCad's stock combined
    Connector:Connector_SFP_and_Cage (built from the same TE 2227302 drawing),
  * every footprint has a courtyard, every referenced 3D model file exists.
Exit status 0 only if all checks pass.
"""
import csv
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import parts as P  # noqa: E402

try:
    import pcbnew
except ImportError:
    sys.exit("pcbnew python module not found - run with KiCad's python (python3 on this box)")

KICAD_FP = "/usr/share/kicad/footprints"
KICAD_3D = "/usr/share/kicad/3dmodels"
REQUIRED = ("LCSC", "MPN", "Manufacturer", "Datasheet", "Footprint")

fails = []
warns = []


def bad(msg):
    fails.append(msg)
    print("  FAIL", msg)


def ok(msg):
    print("  ok  ", msg)


# --------------------------------------------------------------------------- #
def parse_symbols(path):
    """Minimal S-expression walk: {symbol: {'props':{}, 'pins':{num:name}, 'units':n}}."""
    text = open(path, encoding="utf-8").read()
    tok = re.compile(r'\s*(\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+)')
    stack = [[]]
    for m in tok.finditer(text):
        t = m.group(1)
        if t == "(":
            stack.append([])
        elif t == ")":
            n = stack.pop()
            stack[-1].append(n)
        else:
            stack[-1].append(t[1:-1].replace('\\"', '"') if t.startswith('"') else t)
    root = stack[0][0]
    out = {}

    def walk(n, key):
        if isinstance(n, list):
            if n and n[0] == key:
                yield n
            for c in n:
                yield from walk(c, key)

    for s in root:
        if not (isinstance(s, list) and s and s[0] == "symbol"):
            continue
        props = {c[1]: c[2] for c in s if isinstance(c, list) and c and c[0] == "property"}
        pins = {}
        for p in walk(s, "pin"):
            num = next(c[1] for c in p if isinstance(c, list) and c[0] == "number")
            nm = next(c[1] for c in p if isinstance(c, list) and c[0] == "name")
            pins.setdefault(num, nm)
        units = len([c for c in s if isinstance(c, list) and c and c[0] == "symbol"])
        out[s[1]] = dict(props=props, pins=pins, units=units, extends=any(
            isinstance(c, list) and c and c[0] == "extends" for c in s))
    return out


def load_fp(ref):
    lib, name = ref.split(":", 1)
    d = os.path.join(HERE, lib + ".pretty") if lib in (P.LIB,) else os.path.join(KICAD_FP, lib + ".pretty")
    if not os.path.isdir(d):
        return None, f"footprint library dir {d} missing"
    fp = pcbnew.FootprintLoad(d, name)
    if fp is None:
        return None, f"footprint {ref} not found"
    return fp, None


def pads(fp):
    mm = pcbnew.ToMM
    out = []
    for p in fp.Pads():
        pos = p.GetFPRelativePosition()
        out.append(dict(num=p.GetNumber(), x=mm(pos.x), y=mm(pos.y), sx=mm(p.GetSize().x),
                        sy=mm(p.GetSize().y), drill=mm(p.GetDrillSize().x), attr=p.GetAttribute()))
    return out


def resolve_model(path):
    path = path.replace("${KICAD9_3DMODEL_DIR}", KICAD_3D)
    path = path.replace("${KIPRJMOD}/lib", HERE)     # project lives in hardware/rev2/
    return path


def check_footprint_common(ref, fp):
    if fp.GetCourtyard(pcbnew.F_CrtYd).OutlineCount() == 0:
        bad(f"{ref}: no front courtyard")
    for m in fp.Models():
        f = resolve_model(m.m_Filename)
        if not os.path.isfile(f):
            warns.append(f"{ref}: 3D model {m.m_Filename} not present (run tools/bootstrap-kicad-lib.sh)")


# --------------------------------------------------------------------------- #
def kicad_parses(sym_path):
    with tempfile.TemporaryDirectory() as td:
        r = subprocess.run(["kicad-cli", "sym", "export", "svg", "-o", td, sym_path],
                           capture_output=True, text=True)
        n = len([f for f in os.listdir(td) if f.endswith(".svg")])
    return r.returncode, n


def check_library(sym_path, expected):
    print(f"[{os.path.basename(sym_path)}]")
    if not os.path.isfile(sym_path):
        bad(f"{sym_path} missing")
        return {}
    syms = parse_symbols(sym_path)
    rc, nsvg = kicad_parses(sym_path)
    if rc != 0 or nsvg == 0:
        bad(f"kicad-cli could not plot {sym_path} (rc={rc})")
    else:
        ok(f"KiCad parses library: {len(syms)} symbols, {nsvg} unit plots")
    for name in expected:
        if name not in syms:
            bad(f"symbol {name} missing")
    for name, s in syms.items():
        if s["extends"]:
            bad(f"{name}: uses 'extends' (library must be flat)")
        missing = [k for k in REQUIRED if not s["props"].get(k, "").strip() or s["props"].get(k) == "~"]
        if missing:
            bad(f"{name}: empty field(s) {missing}")
        fp, err = load_fp(s["props"].get("Footprint", ":"))
        if err:
            bad(f"{name}: {err}")
            continue
        pad_nums = {p["num"] for p in pads(fp) if p["num"]}
        pin_nums = set(s["pins"])
        if pad_nums != pin_nums:
            bad(f"{name}: pins vs pads mismatch: pins-only {sorted(pin_nums - pad_nums)} "
                f"pads-only {sorted(pad_nums - pin_nums)}")
        else:
            ok(f"{name}: {len(pin_nums)} pin numbers == {len(pad_nums)} pad numbers "
               f"({fp.GetPadCount()} pads) on {s['props']['Footprint']}  LCSC {s['props']['LCSC']}")
        check_footprint_common(s["props"]["Footprint"], fp)
    return syms


def main():
    # ---- usbc_sfp ---------------------------------------------------------
    syms = check_library(os.path.join(HERE, P.LIB + ".kicad_sym"), [p["name"] for p in P.PARTS])
    print("[datasheet pin tables (parts.py)]")
    for part in P.PARTS:
        s = syms.get(part["name"])
        if not s:
            continue
        got = {k: P.norm(v) for k, v in s["pins"].items()}
        want = {k: P.norm(v) for k, v in part["ds_pins"].items()}
        if got != want:
            bad(f"{part['name']}: pin names differ from datasheet: {sorted(set(got.items()) ^ set(want.items()))}")
        elif s["props"].get("LCSC") != part["lcsc"] or s["props"].get("Footprint") != part["footprint"]:
            bad(f"{part['name']}: LCSC/Footprint field differs from parts.py")
        else:
            ok(f"{part['name']}: {len(got)} pin names match datasheet")

    # ---- FPGA -------------------------------------------------------------
    fsyms = check_library(os.path.join(HERE, P.FPGA_LIB + ".kicad_sym"), ["GW5AT-LV15MG132C1_I0"])
    print("[GW5AT-15 MG132 vs generated pinout CSV (from Gowin UG1224E)]")
    csv_path = os.path.join(HERE, "gw5at15_mg132_pinout.csv")
    s = fsyms.get("GW5AT-LV15MG132C1_I0")
    if s and os.path.isfile(csv_path):
        rows = list(csv.DictReader(open(csv_path)))
        table = {r["ball"]: r["name"] for r in rows}
        if len(rows) != 132 or len(table) != 132:
            bad(f"pinout CSV has {len(rows)} rows")
        if s["pins"] != table:
            bad(f"symbol pins differ from CSV: {sorted(set(s['pins'].items()) ^ set(table.items()))[:10]}")
        else:
            ok("132 symbol pins == 132 CSV balls (names identical)")
        if s["units"] != 6:
            bad(f"FPGA symbol has {s['units']} units, expected 6")
        fp, err = load_fp(s["props"]["Footprint"])
        if fp:
            pp = {p["num"]: p for p in pads(fp)}
            rowsL = "ABCDEFGHJKLMNP"
            exp = {f"{r}{c}" for r in rowsL for c in range(1, 15) if r in "ABCMNP" or c <= 3 or c >= 12}
            if set(pp) != exp:
                bad("FPGA footprint ball set != MG132 pattern")
            geo = all(abs(p["x"] - ((int(n[1:]) - 7.5) * 0.5)) < 1e-6 and
                      abs(p["y"] - ((rowsL.index(n[0]) - 6.5) * 0.5)) < 1e-6 and
                      abs(p["sx"] - 0.25) < 1e-6 for n, p in pp.items())
            (ok if geo else bad)("FPGA pads on 0.5 mm grid, A1 top-left at (-3.25,-3.25), d0.25 (UG983E Fig 4-8)")
            for r in rows:
                if abs(float(r["x_mm"]) - pp[r["ball"]]["x"]) > 1e-6 or abs(float(r["y_mm"]) - pp[r["ball"]]["y"]) > 1e-6:
                    bad(f"CSV xy for {r['ball']} differs from footprint")
                    break
    elif not os.path.isfile(csv_path):
        bad("gw5at15_mg132_pinout.csv missing")

    # ---- SFP connector + cage vs KiCad stock combined footprint ------------
    print("[SFP connector + cage vs KiCad Connector:Connector_SFP_and_Cage (TE 2227302 based)]")
    stock = pads(pcbnew.FootprintLoad(os.path.join(KICAD_FP, "Connector.pretty"), "Connector_SFP_and_Cage"))
    con, _ = load_fp(f"{P.LIB}:{P.FP_SFP}")
    cage, _ = load_fp(f"{P.LIB}:{P.FP_CAGE}")
    ours = pads(con) + pads(cage)

    def key(p):
        num = {"CAGE": "SH"}.get(p["num"], p["num"])
        return (num, round(p["x"], 2), round(p["y"], 2), round(p["drill"], 2))
    ks, ko = sorted(map(key, stock)), sorted(map(key, ours))
    if ks == ko:
        ok(f"{len(ko)} pads/holes identical (number, x, y, drill) to stock combined footprint")
    else:
        bad(f"SFP pattern differs from stock: {sorted(set(ks) ^ set(ko))}")

    print("[USB-C footprint copy vs KiCad stock Connector_USB:USB_C_Receptacle_Molex_105450-0101]")
    st = pads(pcbnew.FootprintLoad(os.path.join(KICAD_FP, "Connector_USB.pretty"), P.FP_USBC))
    cp, _ = load_fp(f"{P.LIB}:{P.FP_USBC}")

    def k2(p):
        return (p["num"], round(p["x"], 3), round(p["y"], 3), round(p["sx"], 3), round(p["sy"], 3), round(p["drill"], 3))
    (ok if sorted(map(k2, st)) == sorted(map(k2, pads(cp))) else bad)("pads identical to stock (number, xy, size, drill)")

    print()
    for w in warns:
        print("  WARN", w)
    if fails:
        print(f"{len(fails)} FAILURE(S)")
        sys.exit(1)
    print(f"ALL CHECKS PASSED ({len(warns)} warning(s))")


if __name__ == "__main__":
    main()
