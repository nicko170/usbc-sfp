#!/usr/bin/env python3
"""
OpenSFP-USB Rev 1.0 — Authentic KiCad 9 Manufacturing & Raytraced Render Pipeline
=================================================================================
Invokes REAL `kicad-cli` (KiCad 9.0.8) to:
  1. Run full `kicad-cli pcb drc --severity-all` and assert 0 errors & 0 unconnected nets.
  2. Export authentic KiCad 9 RS-274X Gerbers + Excellon Drills + JLCPCB Gerber ZIP.
  3. Export authentic KiCad 9 Pick-and-Place CPL (`pos`) and Mechanical 3D STEP (`opensfp_usb.step`).
  4. Export KiCad 9 Schematic PDF & SVG (`hardware/kicad/opensfp_usb_schematic.pdf`).
  5. Render photorealistic 3D views using KiCad 9's built-in raytracer (`kicad-cli pcb render`)
     with real official KiCad 9 3D STEP/WRL models:
       - renders/opensfp_kicad_3d_iso_front.png  (Isometric USB-C -> SFP+ hero view)
       - renders/opensfp_kicad_3d_iso_rear.png   (Isometric SFP+ -> USB-C view)
       - renders/opensfp_kicad_3d_top.png        (Orthographic/Perspective Top view)
       - renders/opensfp_kicad_3d_bottom.png     (Bottom view: QSPI flash + BGA decoupling)
"""

import json
import subprocess
import sys
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
KICAD_DIR = ROOT / "hardware" / "kicad"
GERBER_DIR = ROOT / "hardware" / "gerbers"
BOM_DIR = ROOT / "hardware" / "bom"
STEP_DIR = ROOT / "hardware" / "3d"
RENDERS_DIR = ROOT / "renders"

PCB = KICAD_DIR / "opensfp_usb.kicad_pcb"
SCH = KICAD_DIR / "opensfp_usb.kicad_sch"


def run(cmd, desc):
    print(f"==> {desc}")
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.stdout.strip():
        print("   ", res.stdout.strip().replace("\n", "\n    "))
    if res.returncode != 0:
        if res.stderr.strip():
            print("    STDERR:", res.stderr.strip())
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(map(str, cmd))}")
    return res


def run_drc() -> bool:
    drc_json = KICAD_DIR / "drc_report.json"
    run([
        "kicad-cli", "pcb", "drc",
        "--severity-all", "--format", "json",
        "-o", str(drc_json), str(PCB)
    ], "Running REAL KiCad 9 Design Rule Check (kicad-cli pcb drc)")

    data = json.loads(drc_json.read_text())
    violations = data.get("violations", [])
    unconnected = data.get("unconnected_items", [])
    errors = [v for v in violations if v.get("severity") == "error"]
    warnings = [v for v in violations if v.get("severity") == "warning"]

    print(f"    KiCad 9 DRC Summary: {len(errors)} errors, {len(warnings)} warnings, {len(unconnected)} unconnected items")
    if errors:
        print("    Error types:", Counter(v["type"] for v in errors))
        for v in errors[:10]:
            print(f"      - [{v['type']}] {v['description']}")
    if unconnected:
        for u in unconnected[:10]:
            print(f"      - [unconnected] {u['description']}")
    return (len(errors) == 0) and (len(unconnected) == 0)


def export_manufacturing():
    GERBER_DIR.mkdir(parents=True, exist_ok=True)
    STEP_DIR.mkdir(parents=True, exist_ok=True)
    BOM_DIR.mkdir(parents=True, exist_ok=True)

    # Clear old gerbers so only authentic KiCad 9 outputs remain
    for p in GERBER_DIR.glob("*"):
        if p.is_file():
            p.unlink()

    run([
        "kicad-cli", "pcb", "export", "gerbers",
        "-o", str(GERBER_DIR),
        "-l", "F.Cu,In1.Cu,In2.Cu,In3.Cu,In4.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts",
        "--use-drill-file-origin",
        str(PCB)
    ], "Exporting authentic KiCad 9 6-layer RS-274X Gerbers")

    run([
        "kicad-cli", "pcb", "export", "drill",
        "-o", str(GERBER_DIR) + "/",
        "--format", "excellon",
        "--drill-origin", "absolute",
        "--excellon-units", "mm",
        "--generate-map",
        "--map-format", "gerberx2",
        str(PCB)
    ], "Exporting authentic KiCad 9 Excellon Drill files")

    # Package JLCPCB / PCBWay ZIP
    zip_path = GERBER_DIR / "opensfp_usb_rev1_gerbers.zip"
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(GERBER_DIR.glob("*")):
            if f.is_file() and f.name != zip_path.name:
                zf.write(f, f.name)
    print(f"    Packaged {zip_path.name} ({zip_path.stat().st_size:,} bytes)")

    run([
        "kicad-cli", "pcb", "export", "pos",
        "-o", str(BOM_DIR / "kicad_cpl.csv"),
        "--format", "csv", "--units", "mm", "--side", "both",
        str(PCB)
    ], "Exporting authentic KiCad 9 Pick-and-Place CPL")

    run([
        "kicad-cli", "pcb", "export", "step",
        "-o", str(STEP_DIR / "opensfp_usb.step"),
        "--subst-models", "--force",
        str(PCB)
    ], "Exporting Mechanical 3D STEP Assembly (opensfp_usb.step)")

    run([
        "kicad-cli", "pcb", "export", "glb",
        "-o", str(STEP_DIR / "opensfp_usb.glb"),
        "--subst-models", "--force",
        "--include-tracks", "--include-pads",
        "--include-silkscreen", "--include-soldermask",
        str(PCB)
    ], "Exporting Interactive 3D GLB Assembly (opensfp_usb.glb)")

    run([
        "kicad-cli", "sch", "export", "pdf",
        "-o", str(KICAD_DIR / "opensfp_usb_schematic.pdf"),
        str(SCH)
    ], "Exporting KiCad 9 Schematic PDF")


def render_kicad9_3d():
    RENDERS_DIR.mkdir(parents=True, exist_ok=True)
    views = [
        ("opensfp_kicad_3d_iso_front.png", "top",    "-48,0,28",  "1.08", "Isometric Front (USB-C -> FX20 -> ECP5 -> TLK10232 -> SFP+)"),
        ("opensfp_kicad_3d_iso_rear.png",  "top",    "-45,0,-145","1.08", "Isometric Rear (SFP+ Cage -> 10G PHY -> FPGA -> USB-C)"),
        ("opensfp_kicad_3d_top.png",       "top",    "0,0,0",     "1.05", "Top Assembly View (Matte Black ENIG 6-Layer PCB)"),
        ("opensfp_kicad_3d_bottom.png",    "bottom", "0,0,0",     "1.05", "Bottom Assembly View (W25Q64JV QSPI + BGA Decoupling)"),
    ]
    for fname, side, rot, zoom, label in views:
        out = RENDERS_DIR / fname
        cmd = [
            "kicad-cli", "pcb", "render",
            "-o", str(out),
            "--width", "1800", "--height", "1100",
            "--side", side,
            "--quality", "high",
            "--preset", "follow_plot_settings",
            "--floor",
            "--perspective",
            "--background", "opaque",
            "--zoom", zoom,
        ]
        if rot != "0,0,0":
            cmd += ["--rotate", rot]
        cmd.append(str(PCB))
        run(cmd, f"KiCad 9 Raytraced 3D Render: {label}")


def main() -> int:
    drc_ok = run_drc()
    export_manufacturing()
    render_kicad9_3d()
    if not drc_ok:
        print("\n[FAIL] KiCad 9 DRC reported errors or unconnected items!")
        return 1
    print("\n[PASS] KiCad 9 DRC (0 errors, 0 unconnected), Gerbers, STEP, PDF, and Raytraced 3D Renders COMPLETE!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
