"""KiCad 9 schematic writer (MIT).

The electrical model (netlist_model.Sheet) is drawn by a per-sheet module in sch/drawings/ onto a
canvas.Page (placement, wires, power symbols, labels, notes); canvas proves the drawing matches the
model and this module serialises it. Pin numbers/names/positions are read from the library symbol,
never typed.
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


# ---- serialisation ------------------------------------------------------------------------------------
import importlib  # noqa: E402

import canvas  # noqa: E402
import geom  # noqa: E402

COMPANY = "nicko170 / OpenSFP-USB"
DATE = "2026-12-16"
REV = "A"
LICENCE = "Licence: CERN-OHL-S-2.0"
GENERATED = "Generated by hardware/rev2/sch/build_sch.py -- do not edit by hand"
DRAWINGS = Path(__file__).resolve().parent / "drawings"


def _effects(hide=False, justify=None, size=1.27, bold=False):
    font = ["font", ["size", size, size]]
    if bold:
        font.append(["bold", "yes"])
    e = ["effects", font]
    if justify:
        e.append(["justify", *justify])
    if hide:
        e.append(["hide", "yes"])
    return e


def _r(v):
    return round(v, 4)


def body_box(lib_id, unit):
    """Library-coordinate (y-up) box of a unit's body graphics (pins excluded)."""
    box = geom.lib_graphics_box(lib_symbol(lib_id), unit, sexp.kids, sexp.kid)
    if box is None:
        pts = [(x, y) for _n, _nm, _t, x, y, _a, u, _h in symbol_pins(lib_id) if u in (0, unit)] or [(0, 0)]
        box = (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))
    return box


def pin_extent(lib_id, unit):
    """Library box covering the body and every pin line of a unit."""
    x0, y0, x1, y1 = body_box(lib_id, unit)
    for _n, _nm, _t, x, y, _a, u, _h in symbol_pins(lib_id):
        if u in (0, unit):
            x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x), max(y1, y)
    return x0, y0, x1, y1


# field angle that displays horizontally for each symbol rotation, and whether KiCad mirrors the
# justification (measured with kicad-cli SVG export, KiCad 9.0)
_FIELD_ANGLE = {0: (0, False), 90: (270, False), 180: (0, True), 270: (90, False)}
_FLIP = {"left": "right", "right": "left", "center": "center"}


def _two_pin(part):
    return len({p[0] for p in symbol_pins(part.lib_id)}) == 2


def field_positions(part, unit, x, y, rot, mode, mirror=False):
    """[(x, y, hj)] for Reference and Value of a placed unit."""
    bx0, by0, bx1, by1 = geom.place_box(body_box(part.lib_id, unit), x, y, rot, mirror)
    cx, cy = (bx0 + bx1) / 2, (by0 + by1) / 2
    if mode == "auto":
        if _two_pin(part):
            pp = [geom.to_sch(x, y, rot, px, py, mirror) for _n, _nm, _t, px, py, _a, u, _h in symbol_pins(part.lib_id)]
            mode = "right" if abs(pp[0][0] - pp[-1][0]) < 1e-6 else "split"
        else:
            mode = "nw"
    if isinstance(mode, dict):
        return [(x + mode["ref"][0], y + mode["ref"][1], mode["ref"][2] if len(mode["ref"]) > 2 else "left"),
                (x + mode["val"][0], y + mode["val"][1], mode["val"][2] if len(mode["val"]) > 2 else "left")]
    g, p = 1.0, 1.75     # gap to the body, line pitch
    if mode == "right":
        return [(bx1 + g, cy - p / 2 - 0.1, "left"), (bx1 + g, cy + p / 2 + 0.1, "left")]
    if mode == "left":
        return [(bx0 - g, cy - p / 2 - 0.1, "right"), (bx0 - g, cy + p / 2 + 0.1, "right")]
    if mode == "right_of":     # horizontal part: ref + value stacked to its right
        return [(bx1 + g, cy - p / 2 - 0.1, "left"), (bx1 + g, cy + p / 2 + 0.1, "left")]
    if mode == "split":
        return [(cx, by0 - g - 0.4, "center"), (cx, by1 + g + 0.4, "center")]
    if mode == "above":
        return [(cx, by0 - g - 0.4 - p, "center"), (cx, by0 - g - 0.4, "center")]
    if mode == "below":
        return [(cx, by1 + g + 0.4, "center"), (cx, by1 + g + 0.4 + p, "center")]
    ex0, ey0, ex1, ey1 = geom.place_box(pin_extent(part.lib_id, unit), x, y, rot, mirror)
    # pin numbers are drawn above horizontal pins: keep clear of a top-row pin's number
    for _n, _nm, _t, px, py, a, u, _h in symbol_pins(part.lib_id):
        sx, sy = geom.to_sch(x, y, rot, px, py, mirror)
        if u in (0, unit) and abs(sy - ey0) < 1e-6 and (a + rot) % 180 == 0:
            ey0 -= 1.27
            break
    if mode == "nw":
        return [(bx0, ey0 - g - 0.4 - p, "left"), (bx0, ey0 - g - 0.4, "left")]
    if mode == "ne":
        return [(bx1, ey0 - g - 0.4 - p, "right"), (bx1, ey0 - g - 0.4, "right")]
    if mode == "sw":
        return [(bx0, ey1 + g + 0.4, "left"), (bx0, ey1 + g + 0.4 + p, "left")]
    if mode == "se":
        return [(bx1, ey1 + g + 0.4, "right"), (bx1, ey1 + g + 0.4 + p, "right")]
    if mode == "nwse":
        return [(bx0, ey0 - g - 0.4, "left"), (bx1, ey1 + g + 0.4, "right")]
    raise ValueError(f"field mode {mode}")


def _symbol_instance(part, unit, x, y, inst_path, rot=0, fields="auto", uuid=None, show_value=True,
                     mirror=False):
    lib = lib_symbol(part.lib_id)
    props = {str(pr[1]): str(pr[2]) for pr in sexp.kids(lib, "property")}
    props.update({"Reference": part.ref, "Value": part.value})
    props.update(part.fields)
    node = ["symbol", ["lib_id", Q(part.lib_id)], ["at", _r(x), _r(y), rot],
            *([["mirror", "y"]] if mirror else []), ["unit", unit],
            ["exclude_from_sim", "no"], ["in_bom", "no" if part.ref.startswith("#") else "yes"],
            ["on_board", "no" if part.ref.startswith("#") else "yes"],
            ["dnp", "yes" if part.dnp else "no"], ["fields_autoplaced", "no"],
            ["uuid", Q(uuid or uid("sym", part.ref, unit))]]
    fang, flip = _FIELD_ANGLE[rot]
    if part.ref.startswith("#"):
        vis = {}
        if show_value:
            # power symbols: keep the library's value position (above the arrow / below the bar)
            vprop = [pr for pr in sexp.kids(lib, "property") if pr[1] == "Value"][0]
            at = sexp.kid(vprop, "at")
            vx, vy = geom.to_sch(x, y, rot, float(at[1]), float(at[2]))
            vis["Value"] = (vx, vy, "center")
    else:
        (rx, ry, rj), (vx, vy, vj) = field_positions(part, unit, x, y, rot, fields, mirror)
        vis = {"Reference": (rx, ry, rj), "Value": (vx, vy, vj)}
    for k, v in props.items():
        if k.startswith("ki_"):
            continue
        if k in vis:
            fx, fy, hj = vis[k]
            j = [_FLIP[hj] if flip != mirror else hj] if hj != "center" else None
            node.append(["property", Q(k), Q(v), ["at", _r(fx), _r(fy), fang], _effects(False, j)])
        else:
            node.append(["property", Q(k), Q(v), ["at", _r(x), _r(y), 0], _effects(True)])
    for num, *_r_ in symbol_pins(part.lib_id):
        if _r_[5] in (0, unit):
            node.append(["pin", Q(num), ["uuid", Q(uid("pin", part.ref, num, unit))]])
    node.append(["instances", ["project", Q(PROJECT),
                               ["path", Q(inst_path), ["reference", Q(part.ref)], ["unit", unit]]]])
    return node


def power_lib(net):
    if net == "GND":
        return "power:GND"
    for pre, lib in (("3V3", "power:+3V3"), ("1V8", "power:+1V8"), ("1V2", "power:+1V2"),
                     ("RP_1V1", "power:+1V1"), ("VBUS", "power:VBUS"), ("REFCLK", "power:+3V3"),
                     ("CLK25", "power:+3V3")):
        if net.startswith(pre):
            return lib
    return "power:VCC"


def _shape(page, net):
    types = set()
    for p in page.sheet.parts:
        pins = {n: t for n, _nm, t, *_r in symbol_pins(p.lib_id)}
        for num, n in p.pins.items():
            if n == net:
                types.add(pins.get(num, "passive"))
    if types <= {"output", "power_out", "passive"} and "output" in types:
        return "output"
    if types <= {"input", "passive"} and "input" in types:
        return "input"
    if "bidirectional" in types or "tri_state" in types:
        return "bidirectional"
    if "open_collector" in types:
        return "output"
    return "passive"


def _label_node(kind, net, x, y, ang, seed, shape="passive"):
    if kind == "label":
        just = {0: ["left", "bottom"], 180: ["right", "bottom"], 90: ["left", "bottom"],
                270: ["right", "bottom"]}[ang]
        return ["label", Q(net), ["at", _r(x), _r(y), ang], ["fields_autoplaced", "yes"],
                _effects(justify=just), ["uuid", Q(uid("lbl", *seed))]]
    just = {0: ["left"], 180: ["right"], 90: ["left"], 270: ["right"]}[ang]
    return ["global_label", Q(net), ["shape", shape], ["at", _r(x), _r(y), ang],
            ["fields_autoplaced", "yes"], _effects(justify=just), ["uuid", Q(uid("glbl", *seed))],
            ["property", Q("Intersheetrefs"), Q("${INTERSHEET_REFS}"), ["at", _r(x), _r(y), 0],
             _effects(hide=True)]]


def title_block(title, sheet_title=""):
    return ["title_block", ["title", Q(title)], ["date", Q(DATE)], ["rev", Q(REV)], ["company", Q(COMPANY)],
            ["comment", 1, Q(LICENCE)], ["comment", 2, Q(GENERATED)]]


def draw_page(sheet, global_nets, rails):
    """Run the sheet's drawing module (or the automatic grid layout) and verify it."""
    try:
        mod = importlib.import_module(f"drawings.{sheet.name}")
    except ModuleNotFoundError as e:
        if e.name != f"drawings.{sheet.name}":
            raise
        mod = None
    paper = getattr(mod, "PAPER", "A3")
    pg = canvas.Page(sheet, paper, getattr(mod, "TITLE", sheet.name), global_nets, rails, lib=sys.modules[__name__])
    (mod.draw if mod else auto_layout)(pg)
    return pg.finish()


def auto_layout(pg):
    """Fallback for sheets without a drawing module: parts in rows, pins completed with stubs."""
    x, y, row_h = 30.48, 30.48, 0.0
    fw, fh = geom.PAPER[pg.paper]
    for p in pg.parts.values():
        for u in placed_units(p):
            x0, y0, x1, y1 = pin_extent(p.lib_id, u)
            w, h = x1 - x0 + 30.48, y1 - y0 + 15.24
            if x + w > fw - 30 and x > 30.48:
                x, y, row_h = 30.48, y + row_h, 0.0
            pg.place(p.ref, geom.snap(x - x0 + 12.7, 2.54), geom.snap(y + y1 + 5.08, 2.54), unit=u)
            x += w
            row_h = max(row_h, h)


def build_sheet(sheet: Sheet, global_nets, inst_path, file_uuid, rails=frozenset(), page_no=1, title=None):
    for p in sheet.parts:
        validate(p)
    pg = draw_page(sheet, set(global_nets), set(rails))
    used = sorted({p.lib_id for p in sheet.parts} | {power_lib(n) for n, *_ in pg.powers}
                  | ({"power:PWR_FLAG"} if pg.flags else set()))
    out = ["kicad_sch", ["version", SCH_VERSION], ["generator", Q("opensfp_rev2_emitter")],
           ["generator_version", Q("9.0")], ["uuid", Q(file_uuid)], ["paper", Q(pg.paper)],
           title_block(f"OpenSFP-USB rev2 -- {pg.title}", f"Sheet: {sheet.name}"),
           ["lib_symbols", *[lib_symbol(l) for l in used]]]
    for (ref, u), s in pg.placed.items():
        out.append(_symbol_instance(pg.parts[ref], u, s["x"], s["y"], inst_path, s["rot"], s["fields"],
                                    mirror=s["mirror"]))
    base = page_no * 1000
    for i, (net, x, y) in enumerate(pg.powers):
        part = Part_(f"#PWR{base + i:05d}", power_lib(net), net)
        out.append(_symbol_instance(part, 1, x, y, inst_path, uuid=uid("pwr", sheet.name, i),
                                    show_value=net != "GND"))
    for i, (net, x, y) in enumerate(pg.flags):
        part = Part_(f"#FLG{base + i:05d}", "power:PWR_FLAG", "PWR_FLAG")
        out.append(_symbol_instance(part, 1, x, y, inst_path, uuid=uid("flg", sheet.name, i), show_value=False))
    for i, (a, b) in enumerate(pg.wires):
        out.append(["wire", ["pts", ["xy", _r(a[0]), _r(a[1])], ["xy", _r(b[0]), _r(b[1])]],
                    ["stroke", ["width", 0], ["type", "default"]], ["uuid", Q(uid("wire", sheet.name, i))]])
    for i, (x, y) in enumerate(pg.junctions):
        out.append(["junction", ["at", _r(x), _r(y)], ["diameter", 0], ["color", 0, 0, 0, 0],
                    ["uuid", Q(uid("junc", sheet.name, i))]])
    for i, (x, y) in enumerate(pg.ncs):
        out.append(["no_connect", ["at", _r(x), _r(y)], ["uuid", Q(uid("nc", sheet.name, i))]])
    for i, (net, x, y, ang) in enumerate(pg.names):
        kind = "global_label" if net in global_nets else "label"
        out.append(_label_node(kind, net, x, y, ang, (sheet.name, i), _shape(pg, net)))
    out += graphics(pg, sheet.name)
    return out


def graphics(pg, seed):
    out = []
    for i, t in enumerate(pg.texts):
        out.append(["text", Q(t["text"]), ["exclude_from_sim", "no"], ["at", _r(t["x"]), _r(t["y"]), 0],
                    _effects(justify=[t["hj"], t["vj"]], size=t["size"], bold=t["bold"]),
                    ["uuid", Q(uid("text", seed, i))]])
    for i, r in enumerate(pg.rects):
        out.append(["rectangle", ["start", _r(r["x0"]), _r(r["y0"])], ["end", _r(r["x1"]), _r(r["y1"])],
                    ["stroke", ["width", 0.254], ["type", "dash"], ["color", 0, 80, 132, 1]],
                    ["fill", ["type", "none"]], ["uuid", Q(uid("rect", seed, i))]])
    for i, (pts, w) in enumerate(pg.lines):
        out.append(["polyline", ["pts", *[["xy", _r(x), _r(y)] for x, y in pts]],
                    ["stroke", ["width", w], ["type", "solid"], ["color", 0, 80, 132, 1]],
                    ["uuid", Q(uid("line", seed, i))]])
    return out


def Part_(ref, lib_id, value):
    from netlist_model import Part
    return Part(ref, lib_id, value)


def _write(tree, path):
    Path(path).write_text(sexp.dump(tree) + "\n")


def rails_of(sheets):
    """Power rails (drawn with power symbols): every net that carries a PWR_FLAG anywhere, plus the
    nets a power-output pin drives."""
    rails = {"GND"}
    for s in sheets:
        rails |= set(s.power_flags)
        for p in s.parts:
            types = {num: t for num, _n, t, *_r in symbol_pins(p.lib_id)}
            rails |= {n for num, n in p.pins.items() if types.get(num) == "power_out" and n != "NC"}
    return rails


def write_sheet(sheet: Sheet, path: Path, global_nets=frozenset()) -> None:
    """Write a stand-alone (root) schematic containing just this sheet."""
    path = Path(path)
    fu = uid("root", path.stem)
    tree = build_sheet(sheet, set(global_nets) | {"GND"}, f"/{fu}", fu, rails={"GND"})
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
    rails = rails_of(sheets) & (global_nets | {"GND"})
    for s in sheets:
        s.power_flags = [n for n in s.power_flags if n not in driven]
    root_uuid = uid("root", path.stem)
    import root_sheet
    root = ["kicad_sch", ["version", SCH_VERSION], ["generator", Q("opensfp_rev2_emitter")],
            ["generator_version", Q("9.0")], ["uuid", Q(root_uuid)], ["paper", Q(root_sheet.PAPER)],
            title_block(title + " -- block diagram", "Sheet: root"),
            ["lib_symbols"]]
    pages = [["path", Q("/"), ["page", Q("1")]]]
    boxes = root_sheet.layout([s.name for s in sheets])
    for i, s in enumerate(sheets):
        su = uid("sheet", s.name)
        fname = f"{s.name}.kicad_sch"
        x, y, w, h = boxes[s.name]
        root.append(["sheet", ["at", x, y], ["size", w, h], ["exclude_from_sim", "no"],
                     ["in_bom", "yes"], ["on_board", "yes"], ["dnp", "no"],
                     ["fields_autoplaced", "no"],
                     ["stroke", ["width", 0.3048], ["type", "solid"]], ["fill", ["color", 255, 255, 225, 1.0]],
                     ["uuid", Q(su)],
                     ["property", Q("Sheetname"), Q(s.name), ["at", x, _r(y - 0.8), 0],
                      _effects(justify=["left", "bottom"], size=1.8, bold=True)],
                     ["property", Q("Sheetfile"), Q(fname), ["at", x, _r(y + h + 0.8), 0],
                      _effects(justify=["left", "top"])],
                     ["instances", ["project", Q(PROJECT),
                                    ["path", Q(f"/{root_uuid}"), ["page", Q(str(i + 2))]]]]])
        tree = build_sheet(s, global_nets, f"/{root_uuid}/{su}", uid("file", s.name), rails, page_no=i + 2)
        tree.append(["embedded_fonts", "no"])
        _write(tree, path.parent / fname)
    rp = root_sheet.page(boxes)
    root += graphics(rp, "root")
    root.append(["sheet_instances", *pages])
    root.append(["embedded_fonts", "no"])
    _write(root, path)
