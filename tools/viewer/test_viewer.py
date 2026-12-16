#!/usr/bin/env python3
"""Headless end-to-end check of the board viewer (Playwright + Chrome with SwiftShader WebGL).

    tools/viewer/.venv/bin/python tools/viewer/test_viewer.py            # build main checkout, test it
    tools/viewer/.venv/bin/python tools/viewer/test_viewer.py --live     # build the PCB worktree, test it
    tools/viewer/.venv/bin/python tools/viewer/test_viewer.py --pcb F    # dev: force a board file (3D path)
    tools/viewer/.venv/bin/python tools/viewer/test_viewer.py --url http://127.0.0.1:8742/   # test a running server

Each run builds into dist/_check/site-<name>/ (so it never disturbs the live dist/ the service serves),
serves it on an ephemeral 127.0.0.1 port, and asserts:
  * no console errors or page errors;
  * the WebGL canvas rendered non-blank pixels, and the GLB loaded and drew the board when one exists
    (otherwise the 3D view says "Layout in progress");
  * every schematic sheet SVG renders, BOM rows > 0, the status panel is populated;
  * 2D layers / renders render when the board exists; search + inspector work.
Screenshots land in dist/_check/<name>-*.png. Exit status 0 = pass.
"""
from __future__ import annotations

import argparse
import functools
import http.server
import json
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
CHECK = HERE / "dist" / "_check"
BROWSERS = ["/usr/bin/google-chrome", "/usr/bin/chromium"]
MOBILE = {
    "iphone15": {"viewport": {"width": 393, "height": 852}, "device_scale_factor": 3, "is_mobile": True, "has_touch": True,
                 "user_agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"},
    "android": {"viewport": {"width": 412, "height": 915}, "device_scale_factor": 2.625, "is_mobile": True, "has_touch": True,
                "user_agent": "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Mobile Safari/537.36"},
}
GL_ARGS = ["--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist", "--enable-webgl"]


class Quiet(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map, ".glb": "model/gltf-binary",
                      ".js": "text/javascript", ".woff2": "font/woff2", ".svg": "image/svg+xml"}

    def log_message(self, *a):
        pass


def serve(directory: Path) -> tuple[str, http.server.ThreadingHTTPServer]:
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(directory)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}/", srv


class Checker:
    def __init__(self, name: str):
        self.name = name
        self.fails: list[str] = []
        self.notes: list[str] = []

    def ok(self, cond: bool, what: str) -> bool:
        (self.notes if cond else self.fails).append(("PASS " if cond else "FAIL ") + what)
        print(("  ok   " if cond else "  FAIL ") + what, flush=True)
        return cond


def shot(page, c: Checker, label: str) -> None:
    CHECK.mkdir(parents=True, exist_ok=True)
    p = CHECK / f"{c.name}-{label}.png"
    page.screenshot(path=str(p))
    print(f"  shot {p.relative_to(HERE)}", flush=True)


def run_checks(url: str, c: Checker, width: int, height: int) -> None:
    exe = next((b for b in BROWSERS if Path(b).exists()), None)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=exe, args=GL_ARGS)
        page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
        errors: list[str] = []
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("requestfailed", lambda r: errors.append(f"requestfailed: {r.url} {r.failure}"))

        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_selector("body[data-ready='1']", timeout=60_000)
        m = page.evaluate("window.__viewer.manifest")
        c.ok(bool(m and m.get("build_id")), f"build.json loaded (build {m.get('build_id') if m else None}, phase {m.get('phase') if m else None})")

        # ---------------------------------------------------------------- 3D
        page.keyboard.press("1")
        page.wait_for_function("window.__viewer.views.board !== undefined", timeout=30_000)
        if m.get("glb"):
            page.wait_for_function("window.__viewer.views.board.stats().glbLoaded || window.__viewer.views.board.stats().error", timeout=240_000)
            page.wait_for_timeout(1500)
            st = page.evaluate("window.__viewer.views.board.stats()")
            c.ok(st["glbLoaded"] and not st["error"], f"GLB loaded ({st['components']} components, layers {st['layerCounts']})")
            lay = m.get("layout", {})
            if lay.get("tracks") or lay.get("zones"):
                c.ok(st["layerCounts"].get("copper", 0) >= 2, f"copper split into {st['layerCounts'].get('copper', 0)} layers")
            else:
                c.ok(st["layerCounts"].get("pad", 0) >= 2, f"unrouted board: pads split into {st['layerCounts'].get('pad', 0)} copper layers")
            c.ok(st["nonBlank"] > 0.15 and st["distinctColors"] > 40,
                 f"WebGL canvas shows the board: {st['nonBlank']:.0%} covered, {st['distinctColors']} colours, {st['drawCalls']} draw calls")
            shot(page, c, "board-iso")
            page.keyboard.press("t"); page.wait_for_timeout(1200); shot(page, c, "board-top")
            page.keyboard.press("b"); page.wait_for_timeout(1200); shot(page, c, "board-bottom")
            page.keyboard.press("s"); page.wait_for_timeout(1200); shot(page, c, "board-sfp-edge")
            page.keyboard.press("r"); page.wait_for_timeout(1200)
            page.evaluate("window.__viewer.views.board.setExplode(1)"); page.wait_for_timeout(900); shot(page, c, "board-exploded")
            page.evaluate("window.__viewer.views.board.setExplode(0)"); page.wait_for_timeout(500)
            page.keyboard.press("f"); page.wait_for_timeout(1200)
            # click the middle of the first placed top-side part
            ref = page.evaluate("""(() => { const v = window.__viewer; const big = [...v.fps.values()].filter(f => f.inside && f.side === 'F')
                .sort((a, b) => b.bbox[2] * b.bbox[3] - a.bbox[2] * a.bbox[3]); return big[0]?.ref; })()""")
            if ref:
                page.evaluate(f"window.__viewer.focusOn('board', {{type:'comp', ref:'{ref}'}})")
                page.wait_for_timeout(1500)
                c.ok(page.locator("#inspector .insp-ref").inner_text().strip() == ref, f"inspector shows {ref}")
                shot(page, c, "board-selected")
            st = page.evaluate("window.__viewer.views.board.stats()")
            c.ok(st["nonBlank"] > 0.1, f"canvas still rendering after interaction ({st['nonBlank']:.0%})")
            page.keyboard.press("Escape")
        else:
            page.wait_for_timeout(800)
            st = page.evaluate("window.__viewer.views.board.stats()")
            c.ok(st["nonBlank"] > 0.01, f"WebGL canvas rendered non-blank pixels without a board ({st['nonBlank']:.1%}, {st['distinctColors']} colours)")
            state = m.get("layout", {}).get("state")
            visible = page.locator("[data-state='layout-in-progress']").is_visible() or page.locator(".board-banner").is_visible()
            c.ok(visible, f"3D view marked 'layout in progress' (layout state {state})")
            shot(page, c, "board")

        # ---------------------------------------------------------------- schematic
        page.keyboard.press("3")
        page.wait_for_selector("#view-schematic svg[data-sheet]", timeout=30_000)
        sheets = m.get("sheets", [])
        c.ok(len(sheets) >= 1, f"{len(sheets)} schematic sheets in the build")
        for i, s in enumerate(sheets):
            page.evaluate(f"window.__viewer.views.schematic.openSheet({json.dumps(s['path'])})")
            page.wait_for_selector(f"#view-schematic svg[data-sheet={json.dumps(s['path'])}]", timeout=20_000)
            n, w = page.evaluate("""() => { const s = document.querySelector('#view-schematic svg[data-sheet]');
                return [s.querySelectorAll('path,polyline,line,rect,circle,text').length, s.getBBox().width]; }""")
            c.ok(n > 50 and w > 0, f"sheet {s['name']} renders ({n} elements)")
            if i in (0, 1):
                shot(page, c, f"schematic-{s['name']}")
        comp = page.evaluate("window.__viewer.data.components.find(c => c.ref.startsWith('U'))?.ref")
        if comp:
            page.evaluate(f"window.__viewer.select({{type:'comp', ref:'{comp}'}}); window.__viewer.views.schematic.focusComp('{comp}')")
            page.wait_for_timeout(900)
            c.ok(page.locator("#view-schematic .hl rect").count() > 0, f"schematic locates {comp}")
            shot(page, c, "schematic-focus")
            page.keyboard.press("Escape")

        # ---------------------------------------------------------------- BOM
        page.keyboard.press("4")
        page.wait_for_selector("#bom-table tbody tr", timeout=20_000)
        rows = page.locator("#bom-table tbody tr").count()
        c.ok(rows > 0, f"BOM table has {rows} rows")
        lcsc_links = page.locator("#bom-table a[href*='lcsc.com']").count()
        c.ok(lcsc_links > 0, f"BOM links {lcsc_links} LCSC parts")
        shot(page, c, "bom")

        # ---------------------------------------------------------------- status
        page.keyboard.press("5")
        page.wait_for_selector("#status-panel [data-check='build']", timeout=20_000)
        txt = page.locator("#status-panel [data-check='build']").inner_text()
        short = (m.get("git") or {}).get("short") or "?"
        c.ok(short in txt, f"status panel shows commit {short}")
        erc = page.locator("#status-panel [data-check='erc']").inner_text()
        c.ok("errors" in erc, "status panel shows ERC counts")
        if m.get("has_pcb"):
            drc = page.locator("#status-panel [data-check='drc']").inner_text()
            c.ok("errors" in drc or "not run" in drc, "status panel shows DRC counts")
        shot(page, c, "checks")

        # ---------------------------------------------------------------- layers
        page.keyboard.press("2")
        page.wait_for_timeout(600)
        if m.get("layers") and m.get("layout", {}).get("footprints"):
            page.wait_for_selector("#view-layers .stack g[data-layer]", state="attached", timeout=30_000)
            n = page.locator("#view-layers .stack > g[data-layer]").count()
            bw = page.evaluate("document.querySelector('#view-layers .stack').getBBox().width")
            c.ok(n == len(m["layers"]) and bw > 0, f"{n} layer SVGs stacked (bbox width {bw:.1f} mm)")
            shot(page, c, "layers")
            net = page.evaluate("""(() => { const n = window.__viewer.data.pcb?.nets || {};
                return Object.keys(n).filter(k => n[k].t.length).sort((a, b) => n[b].t.length - n[a].t.length)[0]; })()""")
            if net:
                page.evaluate(f"window.__viewer.focusOn('layers', {{type:'net', name:{json.dumps(net)}}})")
                page.wait_for_timeout(800)
                c.ok(page.locator("#view-layers .net-hl > *").count() > 0, f"net {net} highlighted on layers")
                shot(page, c, "layers-net")
                page.keyboard.press("Escape")
        else:
            c.ok(page.locator("#view-layers .empty-state").is_visible(), "2D layers marked 'layout in progress'")
            shot(page, c, "layers")

        # ---------------------------------------------------------------- renders
        page.keyboard.press("6")
        page.wait_for_timeout(800)
        if m.get("renders"):
            page.wait_for_function("[...document.querySelectorAll('#view-renders img')].every(i => i.complete && i.naturalWidth > 0)", timeout=30_000)
            c.ok(True, f"{len(m['renders'])} raytraced renders load")
        shot(page, c, "renders")

        # ---------------------------------------------------------------- search
        page.keyboard.press("4")
        page.keyboard.press("/")
        page.wait_for_selector("#palette:not([hidden])")
        target = comp or page.evaluate("window.__viewer.data.components[0].ref")
        page.keyboard.type(target)
        page.wait_for_timeout(300)
        shot(page, c, "search")
        page.keyboard.press("Enter")
        page.wait_for_timeout(1200)
        c.ok(page.locator("#inspector .insp-ref").inner_text().strip() == target, f"search opens {target} in the inspector")
        shot(page, c, "search-result")

        app_errors = page.evaluate("window.__viewer.errors")
        c.ok(not app_errors, f"no app errors {app_errors[:3]}")
        c.ok(not errors, f"no console errors {errors[:5]}")
        browser.close()


def run_mobile(url: str, c: Checker, profile: str) -> None:
    """Phone-sized checks with touch emulation: every tab reachable, no horizontal overflow, views render."""
    exe = next((b for b in BROWSERS if Path(b).exists()), None)
    tag = f"m-{profile}"
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=exe, args=GL_ARGS)
        ctx = browser.new_context(**MOBILE[profile])
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}") if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_selector("body[data-ready='1']", timeout=60_000)
        m = page.evaluate("window.__viewer.manifest")
        w = MOBILE[profile]["viewport"]["width"]

        def no_overflow(where):
            sw = page.evaluate("Math.max(document.documentElement.scrollWidth, document.body.scrollWidth)")
            c.ok(sw <= w + 1, f"[{profile}] no horizontal overflow on {where} (scrollWidth {sw} <= {w})")

        tabbar = page.locator(".tabs")
        box = tabbar.bounding_box()
        c.ok(box is not None and box["y"] > MOBILE[profile]["viewport"]["height"] - 140, f"[{profile}] tab bar sits at the bottom")
        for view in ("board", "layers", "schematic", "bom", "checks", "renders"):
            btn = page.locator(f".tabs [data-view='{view}']")
            bb = btn.bounding_box()
            c.ok(bb is not None and bb["height"] >= 44 and bb["width"] >= 44, f"[{profile}] {view} tab is a >=44px tap target")
            btn.tap()
            page.wait_for_timeout(700)
            c.ok(page.locator(f"#view-{view}").is_visible(), f"[{profile}] {view} view reachable by tapping its tab")
            if view == "board":
                if m.get("glb"):
                    page.wait_for_function("window.__viewer.views.board.stats().glbLoaded", timeout=240_000)
                    page.wait_for_timeout(1200)
                st = page.evaluate("window.__viewer.views.board.stats()")
                c.ok(st["nonBlank"] > (0.1 if m.get("glb") else 0.01), f"[{profile}] WebGL canvas renders ({st['nonBlank']:.0%} covered)")
            if view == "schematic":
                page.wait_for_selector("#view-schematic svg[data-sheet]", timeout=30_000)
                c.ok(page.locator("#view-schematic svg[data-sheet]").is_visible(), f"[{profile}] schematic visible")
            if view == "bom":
                page.wait_for_selector("#bom-table tbody tr", timeout=20_000)
                card = page.locator("#bom-table tbody tr").first.bounding_box()
                c.ok(card is not None and card["width"] <= w, f"[{profile}] BOM rows render as cards within the screen")
            no_overflow(view)
            page.wait_for_timeout(300)
            shot(page, c, f"{tag}-{view}")
        # 3D layer drawer and inspector sheet
        page.locator(".tabs [data-view='board']").tap()
        page.wait_for_timeout(600)
        if m.get("glb"):
            page.locator(".dock-tools button.only-mobile").tap()
            page.wait_for_timeout(500)
            c.ok(page.locator(".layer-panel").is_visible(), f"[{profile}] 3D layer drawer opens")
            shot(page, c, f"{tag}-board-layers")
            page.locator(".layer-panel .insp-close").tap()
            page.wait_for_timeout(300)
            c.ok(not page.locator(".layer-panel").is_visible(), f"[{profile}] 3D layer drawer closes")
        page.locator("#search-trigger").tap()
        page.wait_for_selector("#palette:not([hidden])")
        target = page.evaluate("window.__viewer.data.components.find(c => c.ref.startsWith('U'))?.ref")
        page.keyboard.type(target)
        page.keyboard.press("Enter")
        page.wait_for_timeout(1500)
        c.ok(page.locator("#inspector").is_visible(), f"[{profile}] part sheet opens for {target}")
        no_overflow("inspector")
        shot(page, c, f"{tag}-inspector")
        c.ok(not errors, f"[{profile}] no console errors {errors[:4]}")
        ctx.close()
        browser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--live", action="store_true")
    g.add_argument("--src", type=Path)
    g.add_argument("--url")
    ap.add_argument("--pcb", type=Path, help="dev: board file to force (exercises the 3D path)")
    ap.add_argument("--name", help="screenshot prefix (default: main / live / fixture)")
    ap.add_argument("--no-build", action="store_true", help="reuse dist/_check/site-<name>")
    ap.add_argument("--size", default="1600x1000")
    ap.add_argument("--no-mobile", action="store_true", help="skip the phone-sized runs")
    ap.add_argument("--only-mobile", action="store_true")
    a = ap.parse_args()
    name = a.name or ("url" if a.url else "fixture" if a.pcb else "live" if a.live else "main")
    w, h = (int(v) for v in a.size.split("x"))
    c = Checker(name)
    print(f"[test_viewer] {name}", flush=True)
    srv = None
    if a.url:
        url = a.url
    else:
        site = CHECK / f"site-{name}"
        if not a.no_build:
            cmd = [sys.executable if Path(sys.executable).name.startswith("python3") else "python3", str(HERE / "build.py"), "--out", str(site)]
            cmd[0] = "/usr/bin/python3"
            if a.live:
                cmd.append("--live")
            if a.src:
                cmd += ["--src", str(a.src)]
            if a.pcb:
                cmd += ["--pcb", str(a.pcb)]
            t0 = time.time()
            rc = subprocess.call(cmd)
            c.ok(rc == 0, f"build.py exited {rc} after {time.time() - t0:.0f}s")
        url, srv = serve(site)
    try:
        if not a.only_mobile:
            try:
                run_checks(url, c, w, h)
            except Exception as e:  # noqa: BLE001
                c.ok(False, f"exception: {e}")
        if not a.no_mobile:
            for prof in MOBILE:
                try:
                    run_mobile(url, c, prof)
                except Exception as e:  # noqa: BLE001
                    c.ok(False, f"[{prof}] exception: {e}")
    finally:
        if srv:
            srv.shutdown()
    (CHECK / f"{name}-result.json").write_text(json.dumps({"name": name, "url": url, "fails": c.fails, "passes": c.notes}, indent=1))
    print(f"[test_viewer] {name}: {'PASS' if not c.fails else 'FAIL'} ({len(c.notes)} passed, {len(c.fails)} failed)")
    return 0 if not c.fails else 1


if __name__ == "__main__":
    sys.exit(main())
