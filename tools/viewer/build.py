#!/usr/bin/env python3
"""Build the OpenSFP-USB rev2 board viewer into tools/viewer/dist/.

    tools/viewer/build.py                      # source = main checkout /root/dev/tid/usbc-sfp
    tools/viewer/build.py --live               # source = PCB worktree (watch layout progress)
    tools/viewer/build.py --src DIR            # any dir containing hardware/rev2
    tools/viewer/build.py --pcb FILE           # dev/test: use this board file instead of the source's

Every output asset is content-addressed (dist/a/<sha>.<ext>) and listed in dist/build.json, which is
rewritten atomically after each phase (schematic -> pcb -> 3d -> renders). The page polls build.json and
reloads only what changed. kicad-cli runs on a staged copy of hardware/rev2 so nothing (caches, .kicad_prl)
is ever written into the source tree, and the file watcher in serve.py never sees its own output.

Missing or unplaced boards are normal while layout is in progress: the schematic, BOM and checks are still
built and the 3D/2D views are marked "layout in progress".
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
WEB = HERE / "web"
NODE_MODULES = HERE / "node_modules"
DEFAULT_SRC = Path("/root/dev/tid/usbc-sfp")
LIVE_SRC = Path("/root/dev/tid/usbc-sfp-wt/pcb")
PROJ = "opensfp_rev2"
RECIPE = "v5"  # bump to invalidate the GLB/render cache when the export recipe changes
SYSTEM_PY = "/usr/bin/python3"  # has KiCad's pcbnew module

LOG_T0 = time.time()


def log(msg: str) -> None:
    print(f"[viewer {time.time() - LOG_T0:6.1f}s] {msg}", flush=True)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:16]


def run(cmd: list[str], cwd: Path | None = None, timeout: int = 600, check: bool = False) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.setdefault("KICAD9_3DMODEL_DIR", "/usr/share/kicad/3dmodels")
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, env=env)
    if check and p.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])} failed ({p.returncode}): {p.stderr[-800:] or p.stdout[-800:]}")
    return p


class Dist:
    """Content-addressed asset store + atomically published manifest."""

    def __init__(self, root: Path):
        self.root = root
        self.assets = root / "a"
        self.assets.mkdir(parents=True, exist_ok=True)
        self.used: set[str] = set()

    def put(self, data: bytes | str, ext: str) -> str:
        if isinstance(data, str):
            data = data.encode()
        name = f"{sha(data)}.{ext}"
        dest = self.assets / name
        if not dest.exists():
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(data)
            tmp.replace(dest)
        self.used.add(name)
        return f"a/{name}"

    def put_file(self, path: Path, ext: str | None = None) -> str:
        return self.put(path.read_bytes(), ext or path.suffix.lstrip("."))

    def publish(self, manifest: dict) -> None:
        tmp = self.root / "build.json.tmp"
        tmp.write_text(json.dumps(manifest, indent=1))
        tmp.replace(self.root / "build.json")

    def gc(self, keep_seconds: int = 600) -> None:
        """Drop assets no longer referenced, after a grace period so open pages can finish loading."""
        now = time.time()
        for f in self.assets.iterdir():
            if f.name not in self.used and now - f.stat().st_mtime > keep_seconds:
                f.unlink(missing_ok=True)


# ----------------------------------------------------------------------------------------------- web
def install_web(out: Path) -> None:
    """Copy the SPA and its vendored runtime dependencies (three.js, fonts) into dist/."""
    if not (NODE_MODULES / "three").exists():
        log("node_modules missing; running npm ci")
        run(["npm", "ci", "--no-audit", "--no-fund"], cwd=HERE, check=True)
    for item in WEB.iterdir():
        dest = out / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)
    vend = out / "vendor"
    three = NODE_MODULES / "three"
    (vend / "three/build").mkdir(parents=True, exist_ok=True)
    for f in ("three.module.js", "three.core.js"):
        shutil.copy2(three / "build" / f, vend / "three/build" / f)
    jsm = three / "examples/jsm"
    for sub in ("controls", "loaders", "libs", "utils", "environments", "postprocessing", "shaders", "lines", "math",
                "curves", "renderers", "objects", "helpers"):
        if (jsm / sub).exists():
            shutil.copytree(jsm / sub, vend / "three/jsm" / sub, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns("*.wasm", "draco", "basis", "ammo*", "rhino3dm", "lottie*",
                                                          "opentype*", "mmdparser*", "tween*",
                                                          "ktx-parse*", "zstddec*", "lil-gui*", "stats*", "potpack*"))
    shutil.copy2(three / "LICENSE", vend / "three/LICENSE")
    # placeholder for static hosting; serve.py answers /_server.json itself with live watcher state
    (out / "_server.json").write_text('{"static": true}')
    fonts = vend / "fonts"
    fonts.mkdir(parents=True, exist_ok=True)
    for pkg, f in (("archivo", "archivo-latin-standard-normal.woff2"),
                   ("archivo", "archivo-latin-ext-standard-normal.woff2"),
                   ("martian-mono", "martian-mono-latin-standard-normal.woff2")):
        shutil.copy2(NODE_MODULES / "@fontsource-variable" / pkg / "files" / f, fonts / f)
        shutil.copy2(NODE_MODULES / "@fontsource-variable" / pkg / "LICENSE", fonts / f"{pkg}-LICENSE.txt")


# ----------------------------------------------------------------------------------------------- source
def git_info(src: Path) -> dict:
    def g(*a):
        p = run(["git", "-C", str(src), *a])
        return p.stdout.strip() if p.returncode == 0 else None

    dirty = g("status", "--porcelain", "--", "hardware/rev2")
    return {
        "commit": g("rev-parse", "HEAD"),
        "short": g("rev-parse", "--short=9", "HEAD"),
        "branch": g("rev-parse", "--abbrev-ref", "HEAD"),
        "subject": g("log", "-1", "--format=%s"),
        "commit_time": g("log", "-1", "--format=%cI"),
        "author": g("log", "-1", "--format=%an"),
        "dirty_files": len([l for l in (dirty or "").splitlines() if l.strip()]),
    }


def stage_source(hw: Path, pcb_override: Path | None) -> Path:
    """Copy the KiCad project into a temp dir so kicad-cli cannot write into the watched source."""
    stage = Path(tempfile.mkdtemp(prefix="opensfp-viewer-"))
    # the layout scripts rewrite the board in place: wait until it has been still for 2 s (max 30 s)
    pcb = hw / f"{PROJ}.kicad_pcb"
    deadline = time.time() + 30
    while pcb.exists() and time.time() < deadline:
        st = pcb.stat()
        if time.time() - st.st_mtime >= 2:
            break
        time.sleep(1)
    for f in hw.iterdir():
        if f.is_file() and (f.name.endswith((".kicad_pro", ".kicad_sch", ".kicad_pcb", ".kicad_dru"))
                            or f.name in ("fp-lib-table", "sym-lib-table")):
            shutil.copy2(f, stage / f.name)
    if (hw / "lib").exists():
        shutil.copytree(hw / "lib", stage / "lib", ignore=shutil.ignore_patterns("__pycache__", "*.py", "*.csv"))
    if pcb_override:
        for f in pcb_override.parent.glob(pcb_override.stem + ".kicad_p*"):
            if f.suffix in (".kicad_pcb",):
                shutil.copy2(f, stage / f"{PROJ}.kicad_pcb")
    return stage


# ----------------------------------------------------------------------------------------------- schematic
SCH_RECOLOR = {
    # KiCad default schematic theme -> viewer dark theme (silkscreen-white on mask-dark)
    "F5F4EF": "1A2027",  # page background
    "EAEAE7": "222A32",
    "FFFFC2": "232B24",  # symbol body fill
    "840000": "D9925F",  # symbol outlines, pins (copper)
    "A90000": "B98A6E",  # pin numbers
    "006464": "7FC4C0",  # references / values / pin names
    "0F0F0F": "C9CEC4",  # labels / text
    "000000": "8A939C",  # frame / title block
    "0000C2": "8FA8FF",  # hierarchical labels / buses
    "000084": "8FA8FF",
    "9B9B98": "5C6670",
    "939390": "5C6670",
    "A4A4A1": "5C6670",
    "DC090D": "F06A5A",
    "725600": "D7B35A",
    "009600": "73C98F",  # wires
    "C2C2C2": "56606A",
    "484848": "6B7580",
}
_HEX = re.compile(r"#([0-9A-Fa-f]{6})")


def recolor_svg(svg: str, table: dict[str, str]) -> str:
    return _HEX.sub(lambda m: "#" + table.get(m.group(1).upper(), m.group(1)), svg)


def strip_svg_preamble(svg: str) -> str:
    i = svg.find("<svg")
    return svg[i:] if i >= 0 else svg


def build_schematic(stage: Path, work: Path, dist: Dist, problems: list) -> dict:
    sch = stage / f"{PROJ}.kicad_sch"
    res = {"sheets": [], "components": [], "nets": {}, "erc": None}
    if not sch.exists():
        problems.append("no root schematic")
        return res

    # netlist: components with fields + sheet, nets with nodes
    net_xml = work / "net.xml"
    p = run(["kicad-cli", "sch", "export", "netlist", "--format", "kicadxml", "-o", str(net_xml), str(sch)], cwd=stage)
    sheet_titles = {}
    if p.returncode == 0 and net_xml.exists():
        root = ET.parse(net_xml).getroot()
        for s in root.find("design").findall("sheet"):
            tb = s.find("title_block/title")
            sheet_titles[s.get("name")] = {"number": int(s.get("number")), "title": tb.text if tb is not None else ""}
        for c in root.find("components"):
            fields = {f.get("name"): (f.text or "") for f in c.findall("fields/field")}
            props = {pp.get("name"): pp.get("value") for pp in c.findall("property")}
            sp = c.find("sheetpath")
            res["components"].append({
                "ref": c.get("ref"),
                "value": c.findtext("value") or "",
                "footprint": c.findtext("footprint") or "",
                "datasheet": (c.findtext("datasheet") or "").strip(),
                "description": c.findtext("description") or "",
                "lcsc": fields.get("LCSC") or props.get("LCSC") or "",
                "mpn": fields.get("MPN") or props.get("MPN") or "",
                "manufacturer": fields.get("Manufacturer") or fields.get("MFR") or "",
                "sheet": sp.get("names") if sp is not None else "/",
                "sheetfile": props.get("Sheetfile", ""),
                "dnp": "dnp" in props or props.get("exclude_from_bom") is not None,
                "fields": {k: v for k, v in fields.items() if k not in ("Footprint", "Datasheet", "Description")},
            })
        for n in root.find("nets"):
            res["nets"][n.get("name")] = {
                "class": n.get("class", ""),
                "nodes": [[nd.get("ref"), nd.get("pin"), nd.get("pinfunction") or ""] for nd in n.findall("node")],
            }
    else:
        problems.append("netlist export failed: " + (p.stderr or p.stdout)[-300:])

    # SVG per sheet
    svg_dir = work / "sch_svg"
    p = run(["kicad-cli", "sch", "export", "svg", "-o", str(svg_dir), str(sch)], cwd=stage)
    if p.returncode != 0:
        problems.append("schematic SVG export failed: " + (p.stderr or p.stdout)[-300:])
    files = sorted(svg_dir.glob("*.svg")) if svg_dir.exists() else []
    order = {v["number"]: k for k, v in sheet_titles.items()}
    sheet_files = {c["sheet"]: c["sheetfile"] for c in res["components"] if c.get("sheetfile")}
    by_name = {}
    for f in files:
        stem = f.stem
        sheet_path = "/" if stem == PROJ else "/" + stem[len(PROJ) + 1:] + "/"
        by_name[sheet_path] = f
    paths = [order[i] for i in sorted(order)] if order else sorted(by_name)
    for sp_ in paths:
        f = by_name.get(sp_)
        if not f:
            # nested sheet file names use the sheet path with '-' separators
            alt = [v for k, v in by_name.items() if k.rstrip("/").split("/")[-1] == sp_.rstrip("/").split("/")[-1]]
            f = alt[0] if alt else None
        if not f:
            continue
        svg = strip_svg_preamble(recolor_svg(f.read_text(), SCH_RECOLOR))
        m = re.search(r'viewBox="([^"]+)"', svg)
        texts = []
        for tm in re.finditer(r'<text x="([\d.\-]+)" y="([\d.\-]+)"[^>]*?font-size="([\d.]+)"[^>]*>([^<]{1,80})</text>', svg):
            texts.append([float(tm.group(1)), float(tm.group(2)), float(tm.group(3)), tm.group(4)])
        name = sp_.strip("/") or "root"
        vb = [float(v) for v in m.group(1).split()] if m else None
        sch_file = stage / (f"{PROJ}.kicad_sch" if sp_ == "/" else sheet_files.get(sp_, name + ".kicad_sch"))
        res["sheets"].append({
            "content": content_box(sch_file, texts, vb),
            "path": sp_,
            "name": name,
            "title": (sheet_titles.get(sp_, {}).get("title") or name).replace(" -- ", " / "),
            "number": sheet_titles.get(sp_, {}).get("number"),
            "svg": dist.put(svg, "svg"),
            "viewBox": [float(v) for v in m.group(1).split()] if m else None,
            "texts": texts,
        })

    # ERC
    erc_json = work / "erc.json"
    p = run(["kicad-cli", "sch", "erc", "--format", "json", "--severity-all", "-o", str(erc_json), str(sch)], cwd=stage)
    if erc_json.exists():
        res["erc"] = summarize_violations(json.loads(erc_json.read_text()))
    else:
        problems.append("ERC failed: " + (p.stderr or p.stdout)[-300:])
    return res


_COORD = re.compile(r"\((?:at|xy|start|end) (-?[\d.]+) (-?[\d.]+)")


def content_box(sch: Path, texts: list, vb: list | None) -> list | None:
    """Extent of what is drawn on a sheet (the generated sheets put a narrow column on a huge page)."""
    xs, ys = [], []
    if sch.exists():
        body = sch.read_text(errors="replace")
        cut = body.find("(lib_symbols")
        end = body.find("\n\t)", cut) if cut >= 0 else -1
        if cut >= 0 and end > cut:  # library symbol graphics use symbol-local coordinates
            body = body[:cut] + body[end:]
        for mm in _COORD.finditer(body):
            xs.append(float(mm.group(1)))
            ys.append(float(mm.group(2)))
        for mm in re.finditer(r"\(at (-?[\d.]+) (-?[\d.]+)\)\s*\(size (-?[\d.]+) (-?[\d.]+)\)", body):
            xs.append(float(mm.group(1)) + float(mm.group(3)))  # hierarchical sheet boxes
            ys.append(float(mm.group(2)) + float(mm.group(4)))
    if vb:
        W, H = vb[2], vb[3]
        for x, y, _, _ in texts:
            if 15 < x < W - 15 and 15 < y < H - 15 and not (x > W - 190 and y > H - 50):
                xs.append(x)
                ys.append(y)
    if not xs:
        return None
    pad = 14.0
    x0, y0, x1, y1 = min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad
    return [round(x0, 2), round(y0, 2), round(x1 - x0, 2), round(y1 - y0, 2)]


def summarize_violations(doc: dict) -> dict:
    items = []
    for s in doc.get("sheets", []):
        for v in s.get("violations", []):
            items.append({**v, "sheet": s.get("path")})
    for v in doc.get("violations", []):
        items.append(v)
    by_sev: dict[str, int] = {}
    by_type: dict[str, int] = {}
    for v in items:
        sev = "excluded" if v.get("excluded") else v.get("severity", "error")
        by_sev[sev] = by_sev.get(sev, 0) + 1
        by_type[v.get("type", "?")] = by_type.get(v.get("type", "?"), 0) + 1
    out = {
        "total": len([v for v in items if not v.get("excluded")]),
        "by_severity": by_sev,
        "by_type": dict(sorted(by_type.items(), key=lambda kv: -kv[1])),
        "items": [{
            "type": v.get("type"), "severity": v.get("severity"), "description": v.get("description"),
            "sheet": v.get("sheet"), "excluded": bool(v.get("excluded")),
            "items": [{"description": i.get("description"), "pos": i.get("pos")} for i in v.get("items", [])][:4],
        } for v in items[:400]],
    }
    if "unconnected_items" in doc:
        out["unconnected"] = len(doc["unconnected_items"])
        out["unconnected_items"] = [{"description": v.get("description"),
                                     "items": [i.get("description") for i in v.get("items", [])][:2]}
                                    for v in doc["unconnected_items"][:200]]
    if "schematic_parity" in doc:
        out["parity"] = len(doc["schematic_parity"])
        out["parity_items"] = [{"description": v.get("description"),
                                "items": [i.get("description") for i in v.get("items", [])][:2]}
                               for v in doc["schematic_parity"][:200]]
    return out


# ----------------------------------------------------------------------------------------------- BOM
def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="") as fh:
        return list(csv.DictReader(fh))


def ref_key(ref: str):
    m = re.match(r"([A-Za-z_#]+)(\d*)", ref)
    return (m.group(1), int(m.group(2) or 0)) if m else (ref, 0)


def build_bom(hw: Path, comps: list[dict], problems: list) -> dict:
    gen = hw / "generated"
    stock: dict[str, dict] = {}
    stock_src = None
    for f in sorted(gen.glob("**/*stock*.json")):
        try:
            doc = json.loads(f.read_text())
            rows = doc if isinstance(doc, list) else doc.get("rows") or doc.get("parts") or list(doc.values())
            for r in rows:
                if isinstance(r, dict) and r.get("lcsc"):
                    stock[r["lcsc"]] = r
            stock_src = str(f.relative_to(hw))
        except Exception as e:  # noqa: BLE001
            problems.append(f"{f.name}: {e}")
    if not stock:
        for r in read_csv(gen / "stock_report.csv"):
            stock[r["lcsc"]] = r
        if stock:
            stock_src = "generated/stock_report.csv"

    groups: dict[tuple, dict] = {}
    for c in comps:
        if c["ref"].startswith("#"):
            continue
        key = (c["value"], c["footprint"], c["lcsc"], c["mpn"], c["dnp"])
        g = groups.setdefault(key, {
            "value": c["value"], "footprint": c["footprint"].split(":")[-1], "lcsc": c["lcsc"], "mpn": c["mpn"],
            "description": c["description"], "datasheet": c["datasheet"], "dnp": c["dnp"], "refs": [], "sheets": set(),
        })
        g["refs"].append(c["ref"])
        g["sheets"].add(c["sheet"].strip("/") or "root")
    rows = []
    for g in groups.values():
        g["refs"].sort(key=ref_key)
        g["sheets"] = sorted(g["sheets"])
        g["qty"] = len(g["refs"])
        s = stock.get(g["lcsc"]) if g["lcsc"] else None
        if s:
            def num(k):
                try:
                    return float(s.get(k)) if s.get(k) not in (None, "") else None
                except (TypeError, ValueError):
                    return None
            g["stock"] = int(num("stock")) if num("stock") is not None else None
            g["unit_usd"] = num("unit_usd") or num("price") or num("unit_price")
            g["basic"] = str(s.get("basic", "")).lower() == "true"
            g["preferred"] = str(s.get("preferred", "")).lower() == "true"
            g["flag"] = s.get("flag") or ""
            g["need"] = int(num("need")) if num("need") is not None else None
            g["ext_usd"] = round(g["unit_usd"] * g["qty"], 4) if g["unit_usd"] is not None else None
        rows.append(g)
    rows.sort(key=lambda r: ref_key(r["refs"][0]))

    cost = parse_cost_md(gen / "cost.md")
    return {"rows": rows, "stock_source": stock_src, "cost": cost,
            "parts": sum(r["qty"] for r in rows if not r["dnp"]), "unique": len([r for r in rows if not r["dnp"]])}


def parse_cost_md(path: Path) -> dict | None:
    if not path.exists():
        return None
    text = path.read_text()
    lines = [l for l in text.splitlines() if l.startswith("|")]
    table = []
    if len(lines) >= 3:
        head = [h.strip() for h in lines[0].strip("|").split("|")]
        for l in lines[2:]:
            cells = [c.strip().replace("**", "") for c in l.strip("|").split("|")]
            table.append(dict(zip(head, cells)))
    notes = [l for l in text.splitlines() if l.strip() and not l.startswith(("|", "#"))]
    return {"table": table, "notes": notes, "markdown": text}


# ----------------------------------------------------------------------------------------------- PCB
LAYER_STYLE = {
    # canonical name -> (default colour, default visible)
    "F.Cu": ("#D88A4E", True), "In1.Cu": ("#C9A04A", False), "In2.Cu": ("#7FAE6A", False),
    "In3.Cu": ("#5FA3B8", False), "In4.Cu": ("#8F86D0", False), "B.Cu": ("#5B8FD9", True),
    "F.Mask": ("#2E7D5B", False), "B.Mask": ("#2E5D7D", False),
    "F.Silkscreen": ("#ECEDE6", True), "B.Silkscreen": ("#B7C3D1", False),
    "F.Paste": ("#9AA3AD", False), "B.Paste": ("#9AA3AD", False),
    "F.Fab": ("#C7B37A", False), "B.Fab": ("#8C9DB3", False),
    "F.Courtyard": ("#E06BAA", False), "B.Courtyard": ("#B06BE0", False),
    "Edge.Cuts": ("#F2E6B8", True), "User.Drawings": ("#9AA3AD", False),
}


def file_hash(paths: list[Path]) -> str:
    h = hashlib.sha256(RECIPE.encode())
    for p in paths:
        if p.exists():
            h.update(p.name.encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]


def build_pcb_fast(stage: Path, work: Path, dist: Dist, problems: list) -> dict | None:
    pcb = stage / f"{PROJ}.kicad_pcb"
    if not pcb.exists():
        return None
    out = work / "pcb.json"
    p = run([SYSTEM_PY, "-I", str(HERE / "extract_pcb.py"), str(pcb), str(out)], timeout=300)
    if p.returncode != 0 or not out.exists():
        problems.append("pcbnew extract failed: " + (p.stderr or p.stdout)[-400:])
        return {"error": "board file could not be read", "stats": {}}
    info = json.loads(out.read_text())

    # 2D layer SVGs (one file per layer, same plot origin for all; the browser re-bases them on plot_origin)
    names = dict(zip(info["board"]["copper_canonical"], info["board"]["copper_layers"]))
    layers = []
    canon = info["board"]["copper_canonical"] + ["F.Mask", "B.Mask", "F.Silkscreen", "B.Silkscreen", "F.Paste",
                                                "B.Paste", "F.Fab", "B.Fab", "F.Courtyard", "B.Courtyard", "Edge.Cuts"]
    svg_dir = work / "pcb_svg"
    svg_dir.mkdir(exist_ok=True)
    for cl in canon:
        f = svg_dir / (cl.replace(".", "_") + ".svg")
        p = run(["kicad-cli", "pcb", "export", "svg", "--mode-single", "--page-size-mode", "2", "--exclude-drawing-sheet",
                 "--drill-shape-opt", "2", "-l", cl, "-o", str(f), str(pcb)], cwd=stage)
        if p.returncode != 0 or not f.exists():
            problems.append(f"SVG export of {cl} failed")
            continue
        svg = strip_svg_preamble(f.read_text())
        # tint-able: every colour becomes currentColor, the page sets the colour per layer
        svg = re.sub(r"(fill|stroke):#[0-9A-Fa-f]{6}", r"\1:currentColor", svg)
        svg = re.sub(r'(fill|stroke)="#[0-9A-Fa-f]{6}"', r'\1="currentColor"', svg)
        m = re.search(r'viewBox="([^"]+)"', svg)
        col, vis = LAYER_STYLE.get(cl, ("#AAAAAA", False))
        layers.append({"id": cl, "name": names.get(cl, cl), "svg": dist.put(svg, "svg"), "color": col, "visible": vis,
                       "viewBox": [float(v) for v in m.group(1).split()] if m else None, "bytes": len(svg)})
    info["layers"] = layers

    # DRC with schematic parity
    drc = work / "drc.json"
    p = run(["kicad-cli", "pcb", "drc", "--format", "json", "--severity-all", "--schematic-parity", "-o", str(drc),
             str(pcb)], cwd=stage, timeout=600)
    if drc.exists():
        info["drc"] = summarize_violations(json.loads(drc.read_text()))
    else:
        problems.append("DRC failed: " + (p.stderr or p.stdout)[-300:])
        info["drc"] = None
    return info


def model_map(stage: Path, pcb_info: dict) -> dict:
    """refdes -> [STEP file] for footprints with exactly one shown model (used to restore STEP colours)."""
    env = {"KICAD9_3DMODEL_DIR": "/usr/share/kicad/3dmodels", "KICAD8_3DMODEL_DIR": "/usr/share/kicad/3dmodels",
           "KICAD7_3DMODEL_DIR": "/usr/share/kicad/3dmodels", "KICAD6_3DMODEL_DIR": "/usr/share/kicad/3dmodels",
           "KIPRJMOD": str(stage)}
    out = {}
    for f in pcb_info.get("footprints", []):
        files = []
        for m in f.get("models", []):
            if not m.get("show", True):
                continue
            p = re.sub(r"\$\{(\w+)\}", lambda mm: env.get(mm.group(1), os.environ.get(mm.group(1), "")), m["file"])
            p = Path(p)
            if not p.is_absolute():
                p = stage / p
            if p.suffix.lower() in (".wrl", ".wrz"):
                for ext in (".step", ".stp", ".STEP"):
                    if p.with_suffix(ext).exists():
                        p = p.with_suffix(ext)
                        break
            if p.suffix.lower() in (".step", ".stp") and p.exists():
                files.append(str(p))
        if files:
            out[f["ref"]] = files
    return out


def vrml_models(stage: Path, pcb_info: dict, dist: Dist) -> list:
    """VRML-only models (no STEP sibling): KiCad's GLB exporter cannot load these, so the page places them itself."""
    env = {"KICAD9_3DMODEL_DIR": "/usr/share/kicad/3dmodels", "KIPRJMOD": str(stage)}
    out = []
    for f in pcb_info.get("footprints", []):
        for m in f.get("models", []):
            if not m.get("show", True):
                continue
            p = Path(re.sub(r"\$\{(\w+)\}", lambda mm: env.get(mm.group(1), os.environ.get(mm.group(1), "")), m["file"]))
            if not p.is_absolute():
                p = stage / p
            if p.suffix.lower() != ".wrl" or not p.exists():
                continue
            if any(p.with_suffix(e).exists() for e in (".step", ".stp", ".STEP")):
                continue
            out.append({"ref": f["ref"], "url": dist.put_file(p, "wrl"), "file": p.name, "x": f["x"], "y": f["y"],
                        "rot": f["rot"], "side": f["side"], "offset": m["offset"], "rotation": m["rotation"],
                        "scale": m["scale"]})
    return out


def build_glb(stage: Path, cache: Path, dist: Dist, problems: list, pcb_info: dict | None = None) -> dict | None:
    pcb = stage / f"{PROJ}.kicad_pcb"
    key = file_hash([pcb, *sorted((stage / "lib").glob("**/*.step")), *sorted((stage / "lib").glob("**/*.kicad_mod"))])
    cdir = cache / f"glb-{key}"
    final = cdir / "board.glb"
    if not final.exists():
        cdir.mkdir(parents=True, exist_ok=True)
        raw = cdir / "raw.glb"
        t0 = time.time()
        p = run(["kicad-cli", "pcb", "export", "glb", "--force", "--subst-models", "--include-tracks", "--include-pads",
                 "--include-zones", "--include-inner-copper", "--include-silkscreen", "--include-soldermask",
                 "-o", str(raw), str(pcb)], cwd=stage, timeout=1200)
        if not raw.exists() or raw.stat().st_size < 1024:
            problems.append("GLB export failed: " + (p.stderr or p.stdout)[-400:])
            shutil.rmtree(cdir, ignore_errors=True)
            return None
        if p.returncode != 0:
            # typically VRML-only models it cannot read; those are placed by the page instead
            msg = (p.stderr or p.stdout)
            skipped = sorted(set(re.findall(r"No model for filename '[^']*/([^/']+)'", msg)))
            (cdir / "export.warn").write_text(", ".join(skipped) or msg[-300:])
        log(f"GLB export {time.time() - t0:.0f}s, {raw.stat().st_size / 1e6:.1f} MB")
        models = cdir / "models.json"
        models.write_text(json.dumps(model_map(stage, pcb_info or {})))
        t0 = time.time()
        p = run(["node", str(HERE / "optimize_glb.mjs"), str(raw), str(final), str(models), str(cache / "step")],
                cwd=HERE, timeout=1200)
        log(f"GLB optimise {time.time() - t0:.0f}s")
        if p.returncode != 0 or not final.exists():
            problems.append("GLB optimise failed (serving raw GLB): " + (p.stderr or p.stdout)[-400:])
            shutil.copy2(raw, final)
        else:
            (cdir / "optimize.log").write_text(p.stdout)
        raw.unlink(missing_ok=True)
    meta = {}
    if (cdir / "optimize.log").exists():
        for line in (cdir / "optimize.log").read_text().splitlines():
            if line.startswith("{"):
                meta = json.loads(line)
    warn = (cdir / "export.warn").read_text() if (cdir / "export.warn").exists() else None
    return {"url": dist.put_file(final, "glb"), "bytes": final.stat().st_size, "meta": meta,
            "vrml": vrml_models(stage, pcb_info or {}, dist), "export_warning": warn}


def render_views(pcb_info: dict | None) -> list:
    """name, label, kicad-cli args (transparent PNGs; the page puts them on its own backdrop).
    The isometric pair looks from the SFP+ end and from the USB-C end, wherever layout puts them."""
    sfp_left = False
    b = (pcb_info or {}).get("board", {})
    if b.get("has_outline"):
        cx = b["outline"][0] + b["outline"][2] / 2
        for f in pcb_info.get("footprints", []):
            if f["ref"].upper().startswith("J") and re.search(r"sfp|74441", f["fpid"].split(":")[-1] + " " + f["value"], re.I):
                sfp_left = f["x"] < cx
                break
    near_sfp, near_usb = ("-50,0,145", "-50,0,-35") if sfp_left else ("-50,0,-35", "-50,0,145")
    return [
        ("top", "Top", ["--side", "top", "--zoom", "1.15"]),
        ("bottom", "Bottom", ["--side", "bottom", "--zoom", "1.15"]),
        ("iso-front", "Isometric, SFP+ end", ["--side", "top", "--rotate", near_sfp, "--perspective", "--zoom", "0.95"]),
        ("iso-rear", "Isometric, USB-C end", ["--side", "top", "--rotate", near_usb, "--perspective", "--zoom", "0.95"]),
    ]


def build_renders(stage: Path, cache: Path, dist: Dist, problems: list, pcb_info: dict | None = None) -> list:
    pcb = stage / f"{PROJ}.kicad_pcb"
    key = file_hash([pcb, *sorted((stage / "lib").glob("**/*.step")), *sorted((stage / "lib").glob("**/*.wrl"))])
    out = []
    views = render_views(pcb_info)
    key = hashlib.sha256((key + json.dumps(views)).encode()).hexdigest()[:16]
    cdir = cache / f"render-{key}"
    cdir.mkdir(parents=True, exist_ok=True)
    for name, label, args in views:
        png = cdir / f"{name}.png"
        if not png.exists():
            t0 = time.time()
            p = run(["kicad-cli", "pcb", "render", "--quality", "high", "--floor", "-w", "2400", "-h", "1500",
                     "--background", "transparent", *args, "-o", str(png), str(pcb)], cwd=stage, timeout=900)
            if p.returncode != 0 or not png.exists():
                problems.append(f"render {name} failed: " + (p.stderr or p.stdout)[-300:])
                continue
            log(f"render {name} {time.time() - t0:.0f}s")
        out.append({"name": name, "label": label, "url": dist.put_file(png, "png")})
    return out


# ----------------------------------------------------------------------------------------------- checks
def build_hs(hw: Path) -> list:
    """Collect high-speed / placement check reports that hardware/rev2 publishes (any of json/csv/md/rpt)."""
    gen = hw / "generated"
    pats = ["*hs*", "*high*speed*", "*check_*", "*placement*", "*impedance*", "*skew*", "*length*", "*drc*report*"]
    seen, out = set(), []
    for pat in pats:
        for f in sorted(gen.glob("**/" + pat)):
            if f in seen or not f.is_file() or f.suffix not in (".json", ".csv", ".md", ".txt", ".rpt"):
                continue
            if f.name in ("erc.rpt",):
                continue
            seen.add(f)
            text = f.read_text(errors="replace")[:200_000]
            item = {"name": str(f.relative_to(hw)), "kind": f.suffix.lstrip("."), "mtime": f.stat().st_mtime}
            if f.suffix == ".json":
                try:
                    item["data"] = json.loads(text)
                except json.JSONDecodeError:
                    item["text"] = text
            elif f.suffix == ".csv":
                item["rows"] = list(csv.DictReader(text.splitlines()))[:500]
            else:
                item["text"] = text
            out.append(item)
    return out


# ----------------------------------------------------------------------------------------------- main
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--src", type=Path, default=None, help="directory containing hardware/rev2")
    ap.add_argument("--live", action="store_true", help=f"use the PCB worktree ({LIVE_SRC})")
    ap.add_argument("--out", type=Path, default=HERE / "dist")
    ap.add_argument("--pcb", type=Path, default=None, help="dev/test: board file to use instead of the source's")
    ap.add_argument("--no-glb", action="store_true")
    ap.add_argument("--no-renders", action="store_true")
    a = ap.parse_args(argv)
    src = (a.src or (LIVE_SRC if a.live else DEFAULT_SRC)).resolve()
    hw = src / "hardware/rev2"
    if not hw.is_dir():
        print(f"error: {hw} does not exist", file=sys.stderr)
        return 2
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    cache = out / ".cache"
    cache.mkdir(exist_ok=True)
    dist = Dist(out)
    started = time.time()
    build_id = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%S") + "-" + sha(os.urandom(8))[:6]
    problems: list[str] = []

    install_web(out)
    work = Path(tempfile.mkdtemp(prefix="opensfp-viewer-work-"))
    stage = stage_source(hw, a.pcb)
    try:
        manifest = {
            "build_id": build_id, "phase": "schematic", "started": started, "built_at": None,
            "source": {"path": str(src), "mode": "live" if src == LIVE_SRC.resolve() else "main",
                       "pcb_override": str(a.pcb) if a.pcb else None},
            "git": git_info(src), "kicad": run(["kicad-cli", "version"]).stdout.strip(),
            "problems": problems, "timings": {},
        }
        t = time.time()
        sch = build_schematic(stage, work, dist, problems)
        bom = build_bom(hw, sch["components"], problems)
        manifest["timings"]["schematic"] = round(time.time() - t, 1)
        has_pcb = (stage / f"{PROJ}.kicad_pcb").exists()
        data = {
            "components": sch["components"], "nets": sch["nets"], "bom": bom,
            "erc": sch["erc"], "hs": build_hs(hw), "pcb": None,
        }
        manifest.update({
            "sheets": sch["sheets"], "has_pcb": has_pcb, "layout": {"state": "no-board" if not has_pcb else "pending"},
            "glb": None, "renders": [], "layers": [],
        })

        def publish(phase: str):
            manifest["phase"] = phase
            manifest["data"] = dist.put(json.dumps(data, separators=(",", ":")), "json")
            manifest["built_at"] = time.time()
            dist.publish(manifest)
            log(f"published phase={phase}")

        publish("schematic" if has_pcb else "complete")
        if has_pcb:
            t = time.time()
            pcb = build_pcb_fast(stage, work, dist, problems)
            manifest["timings"]["pcb"] = round(time.time() - t, 1)
            layers = pcb.pop("layers", []) if pcb else []
            data["pcb"] = pcb
            st = (pcb or {}).get("stats", {})
            placed = bool(pcb and pcb.get("board", {}).get("has_outline") and st.get("footprints")
                          and st.get("placed_frac", 0) >= 0.8)
            routed = bool(placed and st.get("unrouted") == 0 and st.get("tracks", 0) > 0)
            state = "routed" if routed else "placed" if placed else "unplaced" if st.get("footprints") else "empty"
            manifest["layout"] = {"state": state, **st}
            manifest["layers"] = layers
            publish("pcb")
            if not a.no_glb and pcb and "error" not in pcb and st.get("footprints"):
                t = time.time()
                manifest["glb"] = build_glb(stage, cache, dist, problems, pcb)
                manifest["timings"]["glb"] = round(time.time() - t, 1)
                publish("3d")
            if not a.no_renders and placed:
                t = time.time()
                manifest["renders"] = build_renders(stage, cache, dist, problems, pcb)
                manifest["timings"]["renders"] = round(time.time() - t, 1)
            manifest["timings"]["total"] = round(time.time() - started, 1)
            publish("complete")
        dist.gc()
        # keep only the newest cache entries
        for kind in ("glb-", "render-"):
            entries = sorted(cache.glob(kind + "*"), key=lambda p: p.stat().st_mtime, reverse=True)
            for old in entries[4:]:
                shutil.rmtree(old, ignore_errors=True)
        if problems:
            log("problems: " + "; ".join(problems))
        log(f"build {build_id} done in {time.time() - started:.1f}s -> {out}")
        return 0
    finally:
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
