#!/usr/bin/env python3
"""
OpenSFP-USB Rev 1.0 — Automated Hardware & Manufacturing Verification Suite
===========================================================================
Runs REAL industry-standard EDA checks (exits non-zero on ANY failure):
  1. KiCad 9.0.8 Design Rule Check (`kicad-cli pcb drc --severity-all`)
     -> Asserts 0 DRC errors AND 0 unconnected items across all 6 layers!
  2. Physics-Based Controlled-Impedance & Nyquist Loss Audit (`si_impedance_audit.py`)
     -> Verifies 90R USB3, 100R 10G SFI / XAUI / LVDS, 50R L3 GPIF III on JLCPCB JLC06161H-3313.
  3. gerbv RS-274X Gerber & Excellon Drill validation on KiCad 9's exported manufacturing pack.
"""

import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
KICAD_DIR = ROOT / "hardware" / "kicad"
GERBER_DIR = ROOT / "hardware" / "gerbers"
SCRIPTS_DIR = ROOT / "hardware" / "scripts"
PCB = KICAD_DIR / "opensfp_usb.kicad_pcb"


def main() -> int:
    print("=== OpenSFP-USB Rev 1.0 — Full Hardware Verification (KiCad 9 DRC + SI + gerbv) ===")
    failed = False

    # 1. REAL KiCad 9 DRC
    drc_json = KICAD_DIR / "drc_report.json"
    res = subprocess.run([
        "kicad-cli", "pcb", "drc",
        "--severity-all", "--format", "json",
        "-o", str(drc_json), str(PCB)
    ], capture_output=True, text=True)
    if res.returncode != 0 or not drc_json.exists():
        print(f"  [FAIL] kicad-cli pcb drc failed to run: {res.stderr}")
        return 1

    data = json.loads(drc_json.read_text())
    violations = data.get("violations", [])
    unconnected = data.get("unconnected_items", [])
    errors = [v for v in violations if v.get("severity") == "error"]
    warnings = [v for v in violations if v.get("severity") == "warning"]

    if len(errors) == 0 and len(unconnected) == 0:
        print(f"  [PASS] KiCad 9 DRC: 0 errors, 0 unconnected items ({len(warnings)} info/warnings)")
    else:
        print(f"  [FAIL] KiCad 9 DRC: {len(errors)} errors {Counter(v['type'] for v in errors)}, {len(unconnected)} unconnected items")
        failed = True

    # 2. Controlled Impedance & Nyquist Loss Budget Audit
    si_res = subprocess.run(["python3", str(SCRIPTS_DIR / "si_impedance_audit.py")], capture_output=True, text=True)
    if si_res.returncode == 0:
        print("  [PASS] Controlled-Impedance & Nyquist SI Audit: 90R USB3, 100R 10G SFI/XAUI/CLK, 50R GPIF III")
    else:
        print("  [FAIL] SI Impedance Audit:\n" + si_res.stdout)
        failed = True

    # 3. gerbv Validation of KiCad 9 Exported Gerbers & Excellon Drills
    gerber_files = sorted(
        p for p in GERBER_DIR.glob("*")
        if p.suffix.lower() in {".gbr", ".gtl", ".g1", ".g2", ".g3", ".g4", ".gbl", ".gts", ".gbs", ".gto", ".gbo", ".gtp", ".gbp", ".gm1", ".drl"}
    )
    if len(gerber_files) < 12:
        print(f"  [FAIL] Expected >=12 KiCad Gerber/Drill files in {GERBER_DIR}, found {len(gerber_files)}")
        failed = True
    else:
        tmp_png = Path("/tmp/opensfp_gerbv_verify.png")
        g_res = subprocess.run(
            ["gerbv", "-x", "png", "-D", "150", "-o", str(tmp_png)] + [str(f) for f in gerber_files],
            capture_output=True, text=True
        )
        if g_res.returncode == 0 and tmp_png.exists() and tmp_png.stat().st_size > 1000:
            print(f"  [PASS] gerbv Audit: all {len(gerber_files)} KiCad 9 Gerber & Excellon files parsed cleanly")
            tmp_png.unlink(missing_ok=True)
        else:
            print(f"  [FAIL] gerbv parse failed: {g_res.stderr}")
            failed = True

    if failed:
        print("\nHARDWARE VERIFICATION FAILED.")
        return 1
    print("\nALL HARDWARE DRC, IMPEDANCE, AND GERBER CHECKS PASSED (0 ERRORS, 0 UNCONNECTED).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
