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

    # Also render individual copper layers for the interactive layer inspector
    edge = next(iter(sorted(GERBER_DIR.glob("*-Edge_Cuts.gm1"))), None)
    drl = next(iter(sorted(GERBER_DIR.glob("opensfp_usb.drl"))), None)
    singles = [
        ("layer_F_Cu.png", "*-F_Cu.gtl",  "#d4af37"),
        ("layer_SIG1.png", "*-SIG1.g2",   "#2ea043"),
        ("layer_PWR.png",  "*-PWR.g3",    "#388bfd"),
        ("layer_B_Cu.png", "*-B_Cu.gbl",  "#a371f7"),
    ]
    for fname, pat, col in singles:
        m = sorted(GERBER_DIR.glob(pat))
        if m and edge:
            s_files = [str(edge), str(m[0])]
            s_cols = ["-f", "#ffffff", "-f", col]
            if drl:
                s_files.append(str(drl))
                s_cols.extend(["-f", "#f85149"])
            subprocess.run(
                ["gerbv", "-x", "png", "-D", "400", "-B", "4", "-b", "#0d1117"] + s_cols + ["-o", str(RENDERS_DIR / fname)] + s_files,
                check=True,
                stderr=subprocess.DEVNULL,
            )
    print(f"Rendered individual copper inspection layers in {RENDERS_DIR}")


if __name__ == "__main__":
    main()
