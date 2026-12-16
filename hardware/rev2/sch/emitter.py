"""Label-connected KiCad 9 schematic writer (MIT).

Every symbol is placed unrotated on a 2.54 mm grid, in columns. Every connected
pin gets a net label exactly on its connection point (a global label when the
net crosses sheets, a local label otherwise); every "NC" pin gets a no-connect
flag. Pin numbers/names/positions are read from the library symbol, never typed.
"""
import hashlib
import uuid as _uuid
from pathlib import Path

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import sexp  # noqa: E402
from sexp import Q  # noqa: E402

from netlist_model import NC, Sheet  # noqa: E402

HW = Path(__file__).resolve().parents[1]
PROJECT = "opensfp_rev2"
STOCK = Path("/usr/share/kicad/symbols")
LIBS = {"gw5at": HW / "lib" / "gw5at.kicad_sym", "usbc_sfp": HW / "lib" / "usbc_sfp.kicad_sym"}
GRID = 2.54
SCH_VERSION = "20250114"

_lib_cache = {}


def uid(*seed):
    """Deterministic UUID so regenerated files diff cleanly."""
    return str(_uuid.UUID(hashlib.md5("|".join(map(str, seed)).encode()).hexdigest()))


def _lib_file(lib):
    return LIBS.get(lib) or STOCK / f"{lib}.kicad_sym"


def _load_lib(lib):
    if lib not in _lib_cache:
        tree = sexp.parse(_lib_file(lib).read_text())[0]
        _lib_cache[lib] = {s[1]: s for s in sexp.kids(tree, "symbol")}
    return _lib_cache[lib]


def _rename(node, old, new):
    """Rename a symbol and its unit sub-symbols (NAME_u_s)."""
    node = _deep(node)
    node[1] = Q(new)
    for sub in sexp.kids(node, "symbol"):
        if sub[1].startswith(old + "_"):
            sub[1] = Q(new.split(":")[-1] + sub[1][len(old):])
    return node


def _deep(n):
    return [(_deep(c) if isinstance(c, list) else c) for c in n]


def lib_symbol(lib_id):
    """Return the flattened library symbol named "lib:name" (extends resolved)."""
    lib, name = lib_id.split(":", 1)
    syms = _load_lib(lib)
    if name not in syms:
        raise ValueError(f"symbol {lib_id} not found in {_lib_file(lib)}")
    s = syms[name]
    ext = sexp.kid(s, "extends")
    if ext:
        parent = _rename(lib_symbol(f"{lib}:{ext[1]}"), f"{lib}:{ext[1]}", f"{lib}:{ext[1]}")
        pname = ext[1]
        out = [x for x in parent if not (isinstance(x, list) and x[0] == "property")]
        out = [x if not (isinstance(x, list) and x[0] == "symbol") else
               _rename(x, pname, name) for x in out]
        props = [x for x in s if isinstance(x, list) and x[0] == "property"]
        out[1:1] = props
        out[1] = Q(f"{lib}:{name}")
        # sub-symbols of the parent are named after the parent; rename to child
        for sub in sexp.kids(out, "symbol"):
            if sub[1].startswith(pname + "_"):
                sub[1] = Q(name + sub[1][len(pname):])
        return [x for x in out if not (isinstance(x, list) and x[0] == "extends")]
    out = _deep(s)
    out[1] = Q(f"{lib}:{name}")
    return out


def symbol_pins(lib_id):
    """[(number, name, etype, x, y, angle, unit, hidden)] in symbol coords (y up)."""
    s = lib_symbol(lib_id)
    base = lib_id.split(":", 1)[1]
    pins = []
    for sub in sexp.kids(s, "symbol"):
        tail = sub[1][len(base) + 1:] if sub[1].startswith(base + "_") else "0_1"
        unit, style = (int(x) for x in tail.split("_"))
        if style not in (0, 1):
            continue                     # De Morgan alternates: ignore
        for p in sexp.kids(sub, "pin"):
            at = sexp.kid(p, "at")
            hidden = any(c == "hide" for c in p) or any(
                isinstance(c, list) and c[0] == "hide" and c[1] == "yes" for c in p)
            pins.append((str(sexp.kid(p, "number")[1]), str(sexp.kid(p, "name")[1]), p[1],
                         float(at[1]), float(at[2]), int(float(at[3])), unit, hidden))
    return pins


def units_of(lib_id):
    us = {u for *_, u, _h in symbol_pins(lib_id)}
    return sorted(u for u in us if u > 0) or [1]


def placed_units(part):
    return part.units or units_of(part.lib_id)


def validate(part):
    us = placed_units(part)
    pins = [p for p in symbol_pins(part.lib_id) if p[6] in [0, *us]]
    nums = {p[0] for p in pins}
    unknown = set(part.pins) - nums
    if unknown:
        raise ValueError(f"{part.ref}: pins {sorted(unknown)} not in symbol {part.lib_id} units {us}")
    missing = nums - set(part.pins)
    if missing:
        raise ValueError(f"{part.ref}: symbol {part.lib_id} pins {sorted(missing)} not declared "
                         f"(use 'NC' for no-connect)")
    # stacked pins (same unit + same point) must carry the same net
    at = {}
    for num, _n, _t, x, y, _a, unit, _h in pins:
        key = (unit, round(x, 3), round(y, 3))
        if key in at and part.pins[at[key]] != part.pins[num]:
            raise ValueError(f"{part.ref}: stacked pins {at[key]}/{num} on different nets")
        at.setdefault(key, num)


def _effects(hide=False, justify=None, size=1.27):
    e = ["effects", ["font", ["size", size, size]]]
    if justify:
        e.append(["justify", *justify])
    if hide:
        e.append(["hide", "yes"])
    return e


def _prop(name, value, x, y, hide=True, rot=0):
    return ["property", Q(name), Q(value), ["at", round(x, 3), round(y, 3), rot], _effects(hide)]


def _bbox(lib_id, unit):
    pts = [(x, y) for _n, _nm, _t, x, y, _a, u, _h in symbol_pins(lib_id) if u in (0, unit)]
    if not pts:
        pts = [(0, 0)]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), max(xs), min(ys), max(ys)


def _snap(v):
    return round(round(v / GRID) * GRID, 4)


LABEL_W = 30.48       # room for labels either side of a symbol
ROW_GAP = 7.62


def layout(sheet):
    """Column-flow placement -> {(ref, unit): (x, y)} (schematic coords, y down)."""
    pos = {}
    col_x, y, col_w, max_y = 40.64, 30.48, 0.0, 560.0
    for p in sheet.parts:
        for u in placed_units(p):
            x0, x1, y0, y1 = _bbox(p.lib_id, u)
            h = (y1 - y0) + ROW_GAP + 5.08
            w = (x1 - x0) + 2 * LABEL_W
            if y + h > max_y and y > 30.48:
                col_x += col_w
                y, col_w = 30.48, 0.0
            # symbol origin so that its top-most pin sits at y (sch y = origin - sym y)
            ox = _snap(col_x + LABEL_W - x0)
            oy = _snap(y + y1 + 2.54)
            pos[(p.ref, u)] = (ox, oy)
            y += h
            col_w = max(col_w, w)
    return pos


def _label_angle(pin_angle):
    # pin angle = direction from the connection point into the body; text goes the other way
    return (pin_angle + 180) % 360


def _label(kind, net, x, y, ang, seed):
    just = {0: ["left", "bottom"], 180: ["right", "bottom"], 90: ["left", "bottom"], 270: ["right", "bottom"]}[ang]
    if kind == "label":
        return ["label", Q(net), ["at", x, y, ang], ["fields_autoplaced", "yes"],
                _effects(justify=just), ["uuid", Q(uid("lbl", *seed))]]
    just = {0: ["left"], 180: ["right"], 90: ["left"], 270: ["right"]}[ang]
    return ["global_label", Q(net), ["shape", "bidirectional"], ["at", x, y, ang],
            ["fields_autoplaced", "yes"], _effects(justify=just), ["uuid", Q(uid("glbl", *seed))],
            ["property", Q("Intersheetrefs"), Q("${INTERSHEET_REFS}"), ["at", x, y, 0],
             _effects(hide=True)]]


def _symbol_instance(part, unit, x, y, inst_path, extra_props=()):
    lib = lib_symbol(part.lib_id)
    props = {str(pr[1]): str(pr[2]) for pr in sexp.kids(lib, "property")}
    props.update({"Reference": part.ref, "Value": part.value})
    props.update(part.fields)
    node = ["symbol", ["lib_id", Q(part.lib_id)], ["at", x, y, 0], ["unit", unit],
            ["exclude_from_sim", "no"], ["in_bom", "no" if part.ref.startswith("#") else "yes"],
            ["on_board", "no" if part.ref.startswith("#") else "yes"],
            ["dnp", "yes" if part.dnp else "no"], ["uuid", Q(uid("sym", part.ref, unit))]]
    x0, x1, y0, y1 = _bbox(part.lib_id, unit)
    for i, (k, v) in enumerate(props.items()):
        if k.startswith("ki_"):
            continue
        show = k in ("Reference", "Value")
        node.append(_prop(k, v, x + x1 + 2.54, y - y1 - 2.54 + 1.8 * i if show else y, hide=not show))
    for num, *_r in symbol_pins(part.lib_id):
        if _r[5] in (0, unit):
            node.append(["pin", Q(num), ["uuid", Q(uid("pin", part.ref, num, unit))]])
    node.append(["instances", ["project", Q(PROJECT),
                               ["path", Q(inst_path), ["reference", Q(part.ref)], ["unit", unit]]]])
    return node


def _pwr_flag(net, i, x, y, inst_path):
    from netlist_model import Part
    return _symbol_instance(Part(f"#FLG{i:03d}", "power:PWR_FLAG", "PWR_FLAG"), 1, x, y, inst_path)


def build_sheet(sheet: Sheet, global_nets, inst_path, file_uuid, page="1"):
    for p in sheet.parts:
        validate(p)
    used = sorted({p.lib_id for p in sheet.parts} | ({"power:PWR_FLAG"} if sheet.power_flags else set()))
    out = ["kicad_sch", ["version", SCH_VERSION], ["generator", Q("opensfp_rev2_emitter")],
           ["generator_version", Q("9.0")], ["uuid", Q(file_uuid)], ["paper", Q("A0")],
           ["title_block", ["title", Q(f"OpenSFP-USB rev2 -- {sheet.name}")],
            ["comment", 1, Q("Generated by hardware/rev2/sch/build_sch.py -- do not edit")]],
           ["lib_symbols", *[lib_symbol(l) for l in used]]]
    pos = layout(sheet)
    max_x = 0.0
    for p in sheet.parts:
        pins = symbol_pins(p.lib_id)
        for u in placed_units(p):
            ox, oy = pos[(p.ref, u)]
            out.append(_symbol_instance(p, u, ox, oy, inst_path))
            seen = set()
            for num, _nm, _t, px, py, ang, pu, _h in pins:
                if pu not in (0, u):
                    continue
                x, y = round(ox + px, 4), round(oy - py, 4)
                max_x = max(max_x, x)
                if (x, y) in seen:
                    continue
                seen.add((x, y))
                net = p.pins[num]
                if net == NC:
                    out.append(["no_connect", ["at", x, y], ["uuid", Q(uid("nc", p.ref, num, u))]])
                else:
                    kind = "global_label" if net in global_nets else "label"
                    out.append(_label(kind, net, x, y, _label_angle(ang), (sheet.name, p.ref, num, u)))
    # power flags: a PWR_FLAG whose pin carries a label of the net
    fx = _snap(max_x + 60)
    for i, net in enumerate(sheet.power_flags):
        fy = _snap(30.48 + i * 12.7)
        out.append(_pwr_flag(net, sum(map(ord, sheet.name)) * 100 + i, fx, fy, inst_path))
        kind = "global_label" if net in global_nets else "label"
        out.append(_label(kind, net, fx, fy, 270, (sheet.name, "flag", net)))
    for i, n in enumerate(sheet.notes):
        out.append(["text", Q(n), ["exclude_from_sim", "no"], ["at", 20.32, 1000 + i * 5.08, 0],
                    _effects(justify=["left", "bottom"]), ["uuid", Q(uid("note", sheet.name, i))]])
    return out


def _write(tree, path):
    Path(path).write_text(sexp.dump(tree) + "\n")


def write_sheet(sheet: Sheet, path: Path, global_nets=frozenset()) -> None:
    """Write a stand-alone (root) schematic containing just this sheet."""
    path = Path(path)
    fu = uid("root", path.stem)
    tree = build_sheet(sheet, set(global_nets), f"/{fu}", fu)
    tree.append(["sheet_instances", ["path", Q("/"), ["page", Q("1")]]])
    tree.append(["embedded_fonts", "no"])
    _write(tree, path)


def write_root(sheets, path: Path, title="OpenSFP-USB rev2") -> None:
    """Root sheet + one sub-sheet file per Sheet (name.kicad_sch next to the root).
    Nets used on more than one sheet become global labels."""
    path = Path(path)
    count = {}
    for s in sheets:
        for n in s.nets():
            count[n] = count.get(n, 0) + 1
    for s in sheets:
        count.update({n: 2 for n in s.power_flags})
    global_nets = {n for n, c in count.items() if c > 1}
    # a PWR_FLAG on a net that a power-output pin already drives is an ERC error: drop those
    driven = set()
    for s in sheets:
        for p in s.parts:
            types = {num: t for num, _n, t, *_r in symbol_pins(p.lib_id)}
            driven |= {n for num, n in p.pins.items() if types.get(num) == "power_out"}
    for s in sheets:
        s.power_flags = [n for n in s.power_flags if n not in driven]
    root_uuid = uid("root", path.stem)
    root = ["kicad_sch", ["version", SCH_VERSION], ["generator", Q("opensfp_rev2_emitter")],
            ["generator_version", Q("9.0")], ["uuid", Q(root_uuid)], ["paper", Q("A3")],
            ["title_block", ["title", Q(title)],
             ["comment", 1, Q("Generated by hardware/rev2/sch/build_sch.py -- do not edit")]],
            ["lib_symbols"]]
    pages = [["path", Q("/"), ["page", Q("1")]]]
    for i, s in enumerate(sheets):
        su = uid("sheet", s.name)
        fname = f"{s.name}.kicad_sch"
        x, y = 25.4 + (i % 4) * 63.5, 25.4 + (i // 4) * 50.8
        root.append(["sheet", ["at", x, y], ["size", 50.8, 30.48], ["exclude_from_sim", "no"],
                     ["in_bom", "yes"], ["on_board", "yes"], ["dnp", "no"],
                     ["fields_autoplaced", "yes"],
                     ["stroke", ["width", 0.1524], ["type", "solid"]], ["fill", ["color", 0, 0, 0, 0.0]],
                     ["uuid", Q(su)],
                     ["property", Q("Sheetname"), Q(s.name), ["at", x, y - 0.7, 0],
                      _effects(justify=["left", "bottom"])],
                     ["property", Q("Sheetfile"), Q(fname), ["at", x, y + 31.1, 0],
                      _effects(justify=["left", "top"])],
                     ["instances", ["project", Q(PROJECT),
                                    ["path", Q(f"/{root_uuid}"), ["page", Q(str(i + 2))]]]]])
        tree = build_sheet(s, global_nets, f"/{root_uuid}/{su}", uid("file", s.name))
        tree.append(["embedded_fonts", "no"])
        _write(tree, path.parent / fname)
    root.append(["sheet_instances", *pages])
    root.append(["embedded_fonts", "no"])
    _write(root, path)
