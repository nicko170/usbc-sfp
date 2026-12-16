#!/usr/bin/env python3
"""
Render high-resolution 2D fabrication inspection view from KiCad 9's exported
RS-274X Gerbers & Excellon Drill files using `gerbv`.
"""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
GERBER_DIR = ROOT / "hardware" / "gerbers"
RENDERS_DIR = ROOT / "renders"


def main():
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    # Locate authentic KiCad 9 exported Gerber & Drill files
    ordered_patterns = [
        ("*-Edge_Cuts.gm1",    "#ffffff"),
        ("*-F_Cu.gtl",         "#d4af37"),
        ("*-SIG1.g2",          "#2ea043"),
        ("*-B_Cu.gbl",         "#a371f7"),
        ("*-F_Silkscreen.gto", "#e6edf3"),
        ("opensfp_usb.drl",    "#f85149"),
    ]
    files = []
    colors = []
    for pat, col in ordered_patterns:
        matches = sorted(GERBER_DIR.glob(pat))
        if not matches:
            # KiCad 9 default naming uses .gbr for all Gerber layers
            alt_pat = pat.replace(".gm1", ".gbr").replace(".gtl", ".gbr").replace(".g2", ".gbr").replace(".g3", ".gbr").replace(".gbl", ".gbr").replace(".gto", ".gbr")
            matches = sorted(GERBER_DIR.glob(alt_pat))
        if matches:
            files.append(str(matches[0]))
            colors.extend(["-f", col])

    out = RENDERS_DIR / "gerber_composite.png"
    cmd = ["gerbv", "-x", "png", "-D", "450", "-B", "4", "-b", "#0d1117"] + colors + ["-o", str(out)] + files
    subprocess.run(cmd, check=True)
    print(f"Rendered authentic KiCad 9 Gerber composite: {out}")


if __name__ == "__main__":
    main()
