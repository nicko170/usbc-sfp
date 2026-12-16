#!/usr/bin/env python3
#
# OpenSFP-USB rev2 product gateware entry point: the rev A bridge (ncm_bridge.NCMBridge, REVA),
# Gowin build, budget check, C5 flash images.
# MIT License.
#
# Usage: opensfp_rev2.py [--eth 10g|1g] [--build] [--output-dir build/product]
#   --build: Gowin synthesis + P&R + bitstream, tools/gowin_budget.py, img_golden.bin/img_update.bin

import os
import sys
import shutil
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))

def main():
    p = argparse.ArgumentParser(description="OpenSFP-USB rev2 product gateware.")
    p.add_argument("--eth", default="10g", choices=["10g", "1g"])
    p.add_argument("--build", action="store_true")
    p.add_argument("--output-dir", default=os.path.join(HERE, "build", "product"))
    p.add_argument("--version", default=1, type=int, help="Image version (C5 header).")
    a = p.parse_args()
    name = "opensfp_rev2" if a.eth == "10g" else "opensfp_rev2_1g"
    out  = os.path.join(a.output_dir, name)
    cmd  = [sys.executable, os.path.join(HERE, "ncm_bridge.py"), "--output-dir", out]
    if a.eth == "1g":
        cmd += ["--set", "eth_1g=True"]
    if a.build:
        cmd.append("--build")
    rc = subprocess.run(cmd).returncode
    if rc or not a.build:
        sys.exit(rc)
    gw = os.path.join(out, "gateware")
    rc = subprocess.run([sys.executable, os.path.join(HERE, "tools", "gowin_budget.py"), gw]).returncode
    bits = os.path.join(gw, "impl", "pnr", "project.fs")
    shutil.copy(bits, os.path.join(a.output_dir, f"{name}.fs"))
    for slot in (["golden", "update"] if a.eth == "10g" else ["update"]):
        subprocess.run([sys.executable, os.path.join(HERE, "tools", "mkimage.py"), "build",
            "--bitstream", bits, "--slot", slot, "--version", str(a.version),
            "-o", os.path.join(a.output_dir, f"img_{slot}{'' if a.eth == '10g' else '_1g'}.bin")], check=True)
    sys.exit(rc)

if __name__ == "__main__":
    main()
