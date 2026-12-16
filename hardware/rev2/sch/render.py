#!/usr/bin/env python3
"""Render every schematic sheet to PNG for review (MIT).

  python3 sch/render.py [out_dir] [sheet ...]     (default /tmp/sch-render, all sheets)
kicad-cli exports SVG; headless chromium rasterises each page fitted to 2400 px wide.
"""
import shutil
import subprocess
import sys
from pathlib import Path

HW = Path(__file__).resolve().parents[1]


def main(out="/tmp/sch-render", only=()):
    out = Path(out)
    svg = out / "svg"
    shutil.rmtree(svg, ignore_errors=True)
    svg.mkdir(parents=True)
    subprocess.run(["kicad-cli", "sch", "export", "svg", "-o", str(svg), str(HW / "opensfp_rev2.kicad_sch")],
                   check=True, capture_output=True)
    for f in sorted(svg.glob("*.svg")):
        name = f.stem.replace("opensfp_rev2-", "").replace("opensfp_rev2", "root")
        if only and name not in only:
            continue
        html = svg / f"{name}.html"
        # A4/A3 sheets at 2400 px wide; bigger paper scales up so text stays the same size in pixels
        import re
        wmm = float(re.search(r'width="([0-9.]+)mm"', f.read_text()[:2000]).group(1))
        W = max(2400, int(2400 * wmm / 420.0)) if wmm > 430 else 2400
        H = int(W / 1.4142)
        html.write_text(f'<html><body style="margin:0;background:#fff"><img src="{f.name}" '
                        f'style="width:{W}px;height:{H}px;object-fit:contain"></body></html>')
        subprocess.run(["chromium", "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars",
                        f"--window-size={W},{H}", "--default-background-color=ffffffff",
                        f"--screenshot={out / (name + '.png')}", f"file://{html}"],
                       check=True, capture_output=True, timeout=120)
        print(out / f"{name}.png")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "/tmp/sch-render", sys.argv[2:])
